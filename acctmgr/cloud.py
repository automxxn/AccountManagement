"""클라우드(Supabase) 저장소. db.Repository와 같은 메서드를 제공한다.

- 로그인: Supabase Auth (아이디만 입력하면 내부적으로 '아이디@LOGIN_DOMAIN' 이메일로 바꿔 쓴다)
- 읽기: REST(PostgREST) — 서버의 RLS가 볼 수 있는 행만 돌려준다
- 쓰기: RPC 함수 — 서버 함수가 권한을 검사한다 (supabase/schema.sql)
- 데이터는 팀별로 나뉜다. 지금 고른 팀(team_id)의 데이터만 읽고 쓴다.
- 비번/AnyDesk 비번은 팀 열쇠로 암호화해서 올리고, 받아올 때 푼다.
  총관리자는 팀 암호로 모든 팀 열쇠를 열고, 관리자/근무자는 개인 열쇠로 넘겨받은 팀 열쇠를 연다.
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from datetime import datetime, timezone

import httpx

from . import logsetup
from .crypto import Cipher, derive_key, new_key, new_keypair, new_salt, pc_seal, public_of, seal, unseal
from .db import ConflictError, RepoError, bans_from_json, bans_to_json
from .models import DEFAULT_GAMES, PC, Account, Agent, Ban, Character, Location, Profile, Team, launcher_type

LOGIN_DOMAIN = "acctmgr.app"


def to_email(login: str) -> str:
    login = login.strip()
    return login if "@" in login else f"{login}@{LOGIN_DOMAIN}"


class ServerUnclear(RepoError):
    """요청을 보냈는데 답을 못 받음 (인터넷 끊김, 서버 오류). 서버에서 처리됐는지 알 수 없다."""


class KeyChangeUnclear(RepoError):
    """팀 암호를 바꾸는 요청을 보냈는데, 바뀌었는지 확인하지 못함."""


class NeedPassword(RepoError):
    """이 PC에 개인 열쇠가 없어서 비밀번호로 다시 로그인해야 할 때."""


class CloudRepository:
    is_cloud = True

    def __init__(self, url: str, anon_key: str):
        self.url = url.rstrip("/")
        self.anon_key = anon_key.strip()
        self.http = httpx.Client(timeout=20)
        self._auth_lock = threading.RLock()   # 화면 줄과 뒤 작업 줄이 동시에 로그인을 새로 받지 않게
        self.access_token: str | None = None
        self.refresh_token: str | None = None
        self.user_id: str | None = None
        self.me = Profile(display_name="", role="pending")
        self.on_session = None  # 로그인 유지 토큰이 바뀔 때마다 불러줌 (자동 로그인 저장용)
        self.teams: list[Team] = []          # 내가 볼 수 있는 팀
        self.team_id: int | None = None      # 지금 고른 팀
        self.ciphers: dict = {}              # 팀 id → 그 팀 열쇠
        self.master: Cipher | None = None    # 총관리자의 팀 암호 열쇠
        self.master_check: str | None = None  # 그 열쇠로 확인한 서버의 확인값 (팀 암호가 그 뒤로 바뀌었는지 서버가 비교)
        self._key_change_unclear = False      # 팀 암호를 바꾸는 중 답을 못 받음 (다시 켤 때까지 또 바꾸기 금지)
        self.private_key: bytes | None = None  # 내 개인 열쇠(비공개)
        self._password: str | None = None    # 로그인 직후 개인 열쇠를 풀 때만 잠깐 기억
        self._super_kek: tuple[str, bytes] | None = None  # 총관리자: (salt, 로그인 비밀번호로 만든 열쇠) — 팀 암호를 바꾸면 다시 잠그는 데 씀

    @property
    def cipher(self) -> Cipher | None:
        return self.ciphers.get(self.team_id)

    @cipher.setter
    def cipher(self, c: Cipher | None) -> None:
        self.ciphers[self.team_id] = c

    @property
    def actor(self) -> str:
        return self.me.display_name

    @actor.setter
    def actor(self, _v) -> None:  # 클라우드에서는 로그인한 사람 이름을 쓴다
        pass

    # ------------------------------------------------------------------ HTTP
    def _headers(self) -> dict:
        h = {"apikey": self.anon_key, "Content-Type": "application/json"}
        if self.access_token:
            h["Authorization"] = f"Bearer {self.access_token}"
        return h

    def _request(self, method: str, path: str, *, retry: bool = True, **kw):
        used = self.access_token
        try:
            r = self.http.request(method, self.url + path, headers=self._headers(), **kw)
        except httpx.HTTPError:
            raise ServerUnclear("서버에 연결할 수 없어요. 인터넷 연결과 연결 설정(주소)을 확인하세요.")
        if r.status_code == 401 and retry and self.refresh_token and not path.startswith("/auth/"):
            with self._auth_lock:
                if self.access_token == used:   # 다른 줄이 이미 새로 받았으면 그걸 쓴다
                    self._refresh()
            return self._request(method, path, retry=False, **kw)
        if r.status_code >= 500:
            raise ServerUnclear(str(self._error(r)))
        if r.status_code >= 400:
            raise self._error(r)
        if not r.content:
            return None
        return r.json()

    @staticmethod
    def _error(r: httpx.Response) -> RepoError:
        try:
            j = r.json()
        except ValueError:
            j = {}
        msg = j.get("message") or j.get("msg") or j.get("error_description") or j.get("error") or r.text
        low = str(msg).lower()
        if "invalid login credentials" in low:
            return RepoError("아이디 또는 비밀번호가 틀렸어요.")
        if "already registered" in low or "already exists" in low:
            return RepoError("이미 가입된 아이디예요.")
        if "email not confirmed" in low:
            return RepoError("이메일 인증이 꺼져 있지 않아요. Supabase 설정에서 'Confirm email'을 꺼 주세요.")
        if "password should be" in low:
            return RepoError("비밀번호가 너무 짧아요. 6자 이상으로 정하세요.")
        # 프로그램은 새 버전인데 서버 SQL이 예전 것일 때 (새 명령·새 기능을 서버가 모름)
        if "pc_commands_kind_check" in low or "could not find the function" in low \
                or ("column" in low and "does not exist" in low):
            return RepoError("서버 설정(SQL)이 프로그램보다 예전 버전이에요. 총관리자가 Supabase SQL Editor에서 "
                             "supabase/schema.sql 전체를 다시 실행하면 돼요.\n(자세한 내용: " + str(msg) + ")")
        if "먼저" in str(msg):
            return ConflictError(str(msg))
        return RepoError(str(msg))

    def _get(self, path: str, params: dict | None = None):
        return self._request("GET", "/rest/v1/" + path, params=params) or []

    def _rpc(self, fn: str, args: dict):
        return self._request("POST", "/rest/v1/rpc/" + fn, json=args)

    # ------------------------------------------------------------------ 로그인
    def _take_session(self, j: dict) -> None:
        if not j or not j.get("access_token"):
            raise RepoError("가입은 됐지만 바로 로그인되지 않았어요. Supabase 설정에서 'Confirm email'을 꺼 주세요.")
        self.access_token = j["access_token"]
        self.refresh_token = j.get("refresh_token")
        self.user_id = j.get("user", {}).get("id")
        if self.on_session and self.refresh_token:
            self.on_session(self.refresh_token)

    def sign_in(self, login: str, password: str) -> None:
        j = self._request("POST", "/auth/v1/token?grant_type=password",
                          json={"email": to_email(login), "password": password})
        self._take_session(j)
        self._password = password
        self.load_me()

    def sign_in_with_token(self, refresh_token: str) -> None:
        """저장해 둔 로그인 유지 토큰으로 로그인 (자동 로그인)."""
        self.refresh_token = refresh_token
        try:
            self._refresh()
        except RepoError:
            raise RepoError("자동 로그인 정보가 만료됐어요. 다시 로그인하세요.")
        self.load_me()

    def sign_up(self, login: str, password: str, display_name: str) -> None:
        j = self._request("POST", "/auth/v1/signup",
                          json={"email": to_email(login), "password": password,
                                "data": {"display_name": display_name.strip()}})
        self._take_session(j)
        self._password = password
        self.load_me()

    def _refresh(self) -> None:
        j = self._request("POST", "/auth/v1/token?grant_type=refresh_token",
                          json={"refresh_token": self.refresh_token}, retry=False)
        self._take_session(j)

    def load_me(self) -> Profile:
        rows = self._get("profiles", {"select": "*,team_members(team_id)", "id": f"eq.{self.user_id}"})
        if not rows:
            raise RepoError("프로필이 없어요. supabase/schema.sql을 먼저 실행했는지 확인하세요.")
        self.me = self._profile(rows[0])
        return self.me

    # ------------------------------------------------------------------ 총관리자의 팀 암호
    def team_key_info(self) -> tuple[str, str] | None:
        """(salt, 확인값). 총관리자만 읽을 수 있다."""
        rows = {r["key"]: r["value"] for r in self._get("app_settings", {"select": "key,value"})}
        if "key_salt" in rows and "key_check" in rows:
            return rows["key_salt"], rows["key_check"]
        return None

    def create_team_key(self, passphrase: str) -> bytes:
        salt = new_salt()
        key = derive_key(passphrase, salt)
        cipher = Cipher(key)
        check = cipher.check_token()
        self._rpc("set_team_key", {"p_salt": salt, "p_check": check})
        self.master, self.master_check = cipher, check
        self._open_teams_as_super()
        return key

    def unlock(self, key: bytes) -> bool:
        info = self.team_key_info()
        if not info:
            return False
        cipher = Cipher(key)
        if cipher.verify(info[1]):
            self.master, self.master_check = cipher, info[1]
            self._open_teams_as_super()
            return True
        return False

    def unlock_with_passphrase(self, passphrase: str) -> bytes | None:
        info = self.team_key_info()
        if not info:
            return None
        key = derive_key(passphrase, info[0])
        return key if self.unlock(key) else None

    # 총관리자는 팀 암호 열쇠를 로그인 비밀번호로도 잠가 서버(super_secrets)에 둔다 → 어느 PC에서든 아이디·비밀번호만으로 열림
    def take_login_password(self) -> str | None:
        """로그인할 때 입력한 비밀번호를 한 번만 꺼내 준다 (자동 로그인이면 None)."""
        pw, self._password = self._password, None
        return pw

    def _super_secret(self) -> dict | None:
        rows = self._get("super_secrets", {"select": "salt,box,key_check", "user_id": f"eq.{self.user_id}"})
        return rows[0] if rows and rows[0].get("box") else None

    def has_login_unlock(self) -> bool:
        return self._super_secret() is not None

    def check_login_password(self, password: str) -> bool:
        """지금 로그인한 사람의 비밀번호가 맞는지 서버에 물어본다 (지금 로그인 상태는 바꾸지 않음)."""
        try:
            r = self.http.request("POST", self.url + "/auth/v1/token?grant_type=password", headers=self._headers(),
                                  json={"email": to_email(self.me.login), "password": password})
        except httpx.HTTPError:
            raise ServerUnclear("서버에 연결할 수 없어요. 인터넷 연결을 확인하세요.")
        return r.status_code == 200 and (r.json() or {}).get("user", {}).get("id") == self.user_id

    def unlock_with_login(self, password: str) -> bytes | None:
        """로그인 비밀번호로 잠가 둔 팀 암호 열쇠로 연다. 연 열쇠를 돌려준다."""
        row = self._super_secret()
        if not row:
            return None
        kek = derive_key(password, row["salt"])
        key = Cipher(kek).unwrap(row["box"])
        if key and self.unlock(key):
            self._super_kek = (row["salt"], kek)
            return key
        return None

    def save_login_unlock(self, password: str | None = None) -> None:
        """지금 열린 팀 암호 열쇠를 로그인 비밀번호로 잠가 서버에 둔다 (이미 같으면 그대로)."""
        if not self.me.is_super or self.master is None:
            return
        row = self._super_secret()
        if password is not None:
            if row and row.get("key_check") == self.master_check:
                kek = derive_key(password, row["salt"])
                if Cipher(kek).unwrap(row["box"]) == self.master.key:
                    self._super_kek = (row["salt"], kek)
                    return
            salt = new_salt()
            self._super_kek = (salt, derive_key(password, salt))
        if not self._super_kek:
            return
        salt, kek = self._super_kek
        self._rpc("set_super_secret", {"p_salt": salt, "p_box": Cipher(kek).wrap(self.master.key),
                                       "p_check": self.master_check})

    def change_team_key(self, passphrase: str, save_new_key=None) -> bytes:
        """총관리자 팀 암호를 새로 정한다 (지금 암호는 몰라도 됨: 이미 열려 있는 열쇠를 쓴다). 새 열쇠를 돌려준다.

        팀 열쇠는 바꾸지 않고 새 암호로 다시 잠그기만 하므로 계정 비밀번호는 그대로다.
        1) 모든 팀 열쇠를 열어 확인 → 2) 새 암호로 잠그고, 암호부터 다시 계산해서 풀리는지 확인
        → 3) save_new_key(새 열쇠)로 이 PC에 먼저 저장 → 4) 서버에서 한 번에 바꿈.
        3까지 실패하면 서버는 그대로다. 4의 답을 못 받으면 서버를 다시 읽어 확인한다.
        """
        m = self.master
        if not self.me.is_super or m is None:
            raise RepoError("총관리자만 팀 암호를 바꿀 수 있어요.")
        if len(passphrase) < 8:
            raise RepoError("팀 암호는 8자 이상이어야 해요.")
        if self._key_change_unclear:
            raise RepoError("방금 팀 암호가 바뀌었는지 확인하지 못했어요. AM을 완전히 껐다가 다시 켠 뒤에 하세요.")
        info = self.team_key_info()
        if not info or not m.verify(info[1]):
            raise RepoError("다른 PC에서 팀 암호를 이미 바꿨어요. AM을 다시 켜고 새 팀 암호를 입력하세요. (지금 바뀐 것은 없어요)")
        teams = self.list_teams()
        boxes = {r["team_id"]: r["box"] for r in self._get("team_master", {"select": "team_id,box"})}
        keys = {}
        for t in teams:
            key = m.unwrap(boxes.get(t.id, ""))
            if key is None or not t.key_check or not Cipher(key).verify(t.key_check):
                raise RepoError(f"'{t.name}' 팀의 열쇠를 열 수 없어서 멈췄어요. 바뀐 것은 없어요.")
            keys[t.id] = key
        if not keys:
            raise RepoError("팀이 없어서 바꿀 수 없어요.")
        salt = new_salt()
        new_key_ = derive_key(passphrase, salt)
        new = Cipher(new_key_)
        check = new.check_token()
        new_boxes = {str(tid): new.wrap(k) for tid, k in keys.items()}
        again = Cipher(derive_key(passphrase, salt))   # 다음에 암호를 입력했을 때와 똑같이 계산해서 확인
        if not again.verify(check) or any(again.unwrap(new_boxes[str(tid)]) != k for tid, k in keys.items()):
            raise RepoError("새 암호로 잠근 열쇠를 확인하지 못해서 멈췄어요. 바뀐 것은 없어요.")
        if save_new_key:
            save_new_key(new_key_)
        try:
            self._rpc("change_team_key", {"p_old_check": info[1], "p_salt": salt, "p_check": check, "p_boxes": new_boxes})
        except Exception as e:   # noqa: BLE001
            # 서버가 분명히 거절한 것(4xx)만 '안 바뀜'. 끊김, 서버 오류, 깨진 답은 서버를 다시 읽어 확인한다
            if isinstance(e, RepoError) and not isinstance(e, ServerUnclear):
                raise
            if not self._key_changed_to(check):
                self._key_change_unclear = True   # 다시 켜기 전에는 또 바꾸지 못하게 (저장해 둔 새 열쇠를 덮어쓰지 않게)
                raise KeyChangeUnclear("서버의 답을 받지 못해서 팀 암호가 바뀌었는지 확인하지 못했어요.") from e
        self.master, self.master_check = new, check
        try:
            self.save_login_unlock()   # 로그인 비밀번호로 잠근 사본도 새 열쇠로 (이번에 비밀번호로 로그인했을 때만 가능)
        except RepoError as e:
            logsetup.log.warning("총관리자 로그인 열쇠 다시 잠그기 실패: %s", e)
        return new_key_

    def _key_changed_to(self, check: str, tries: int = 4, wait: float = 1.5) -> bool:
        """답을 못 받은 '팀 암호 바꾸기'가 서버에서 처리됐는지 몇 번 확인. 못 봤다고 해서 안 바뀐 것은 아니다 (늦게 될 수 있음)."""
        for i in range(tries):
            if i:
                time.sleep(wait)
            try:
                info = self.team_key_info()
            except RepoError:
                continue
            if info and info[1] == check:
                return True
        return False

    def _open_teams_as_super(self) -> None:
        """팀 암호로 모든 팀 열쇠를 연다. 열쇠가 아직 없는 팀은 새로 만들어 저장한다."""
        m = self.master
        for _ in range(2):  # 새 열쇠를 저장했으면 한 번 더 읽어서 서버에 남은 값으로 맞춘다
            self.teams = self.list_teams()
            boxes = {r["team_id"]: r["box"] for r in self._get("team_master", {"select": "team_id,box"})}
            saved = False
            for t in self.teams:
                key = m.unwrap(boxes[t.id]) if t.id in boxes else None
                if key is None and t.key_check and m.verify(t.key_check):
                    key = m.key  # 1팀: 예전부터 팀 암호 열쇠 자체가 팀 열쇠
                    if t.id not in boxes:   # 이미 있으면 다른 PC에서 새 팀 암호로 다시 잠근 것 → 건드리지 않음
                        self._rpc("set_team_secret", {"p_id": t.id, "p_check": "", "p_box": m.wrap(key),
                                                      "p_master": self.master_check})
                elif key is None and not t.key_check:
                    key = new_key()
                    self._rpc("set_team_secret", {"p_id": t.id, "p_check": Cipher(key).check_token(),
                                                  "p_box": m.wrap(key), "p_master": self.master_check})
                    saved = True
                    continue
                if key and Cipher(key).verify(t.key_check):
                    self.ciphers[t.id] = Cipher(key)
                else:
                    logsetup.log.warning("팀 열쇠를 열지 못함: %s", t.name)
            if not saved:
                break
        self._pick_team()

    # ------------------------------------------------------------------ 개인 열쇠 (관리자/근무자)
    def open_personal_key(self, stored_private: bytes | None) -> bytes:
        """내 개인 열쇠를 준비한다 (이 PC에 저장된 것 → 서버에 비밀번호로 잠긴 것 → 새로 만들기).
        이 PC에 저장할 비공개 열쇠를 돌려준다."""
        pw, self._password = self._password, None
        rows = self._get("user_keys", {"select": "public_key", "user_id": f"eq.{self.user_id}"})
        server_pub = rows[0]["public_key"] if rows else None
        sec = self._get("user_secrets", {"select": "salt,box", "user_id": f"eq.{self.user_id}"})
        sec = sec[0] if sec else {"salt": "", "box": ""}
        priv = stored_private if stored_private and server_pub == public_of(stored_private) else None
        if priv is None and server_pub and pw and sec["box"]:
            p = Cipher(derive_key(pw, sec["salt"])).unwrap(sec["box"])
            if p and public_of(p) == server_pub:
                priv = p
        if priv is None and server_pub and not pw:
            raise NeedPassword("이 PC에서는 처음이라 비밀번호로 한 번 로그인해야 해요.")
        if priv is None:
            priv, _pub = new_keypair()
            self._register_key(priv, pw)
        elif pw and not sec["box"]:
            self._register_key(priv, pw)  # 비밀번호를 알게 됐으니 다른 PC용 사본도 올려 둔다
        self.private_key = priv
        self._open_teams_as_member()
        return priv

    def _register_key(self, priv: bytes, pw: str | None) -> None:
        salt, box = "", ""
        if pw:
            salt = new_salt()
            box = Cipher(derive_key(pw, salt)).wrap(priv)
        self._rpc("register_key", {"p_public": public_of(priv), "p_salt": salt, "p_box": box})

    def _open_teams_as_member(self) -> None:
        self.teams = self.list_teams()
        mine = public_of(self.private_key)
        by_id = {t.id: t for t in self.teams}
        self.ciphers = {}
        for r in self._get("team_keys", {"select": "team_id,public_key,sealed", "user_id": f"eq.{self.user_id}"}):
            t = by_id.get(r["team_id"])
            if not t or r["public_key"] != mine:
                continue
            key = unseal(r["sealed"], self.private_key)
            if key and Cipher(key).verify(t.key_check):
                self.ciphers[t.id] = Cipher(key)
        self._pick_team()

    def reopen_keys(self) -> None:
        """팀이나 열쇠가 바뀌었을 수 있으니 다시 연다 (새로고침할 때)."""
        if self.master:
            self._open_teams_as_super()
        elif self.private_key:
            self._open_teams_as_member()

    def missing_key_teams(self) -> list[Team]:
        """속해 있지만 아직 열쇠를 못 받은 팀."""
        return [t for t in self.teams if t.id not in self.ciphers]

    def usable_teams(self) -> list[Team]:
        return [t for t in self.teams if t.id in self.ciphers]

    def _pick_team(self) -> None:
        usable = self.usable_teams()
        if not any(t.id == self.team_id for t in usable):
            self.team_id = usable[0].id if usable else None

    def grant_missing_keys(self) -> int:
        """내가 열쇠를 가진 팀의 사람들 중 아직 팀 열쇠를 못 받은 사람에게 넘겨준다. 넘겨준 수."""
        if not self.me.is_admin:
            return 0
        teams = [tid for tid in self.ciphers if tid is not None]
        if not teams:
            return 0
        ids = ",".join(str(t) for t in teams)
        members = self._get("team_members", {"select": "team_id,user_id", "team_id": f"in.({ids})"})
        pubs = {r["user_id"]: r["public_key"] for r in self._get("user_keys", {"select": "user_id,public_key"})}
        have = {(r["team_id"], r["user_id"]): r["public_key"]
                for r in self._get("team_keys", {"select": "team_id,user_id,public_key", "team_id": f"in.({ids})"})}
        n = 0
        for m in members:
            tid, uid = m["team_id"], m["user_id"]
            pub = pubs.get(uid)
            if uid == self.user_id or not pub or have.get((tid, uid)) == pub:
                continue
            try:
                self._rpc("grant_team_key", {"p_team": tid, "p_user": uid, "p_public": pub,
                                             "p_sealed": seal(self.ciphers[tid].key, pub)})
                n += 1
            except RepoError as e:
                logsetup.log.warning("팀 열쇠 넘겨주기 실패 (%s, %s): %s", tid, uid, e)
        return n

    # ------------------------------------------------------------------ 팀
    def list_teams(self) -> list[Team]:
        return [Team(r["id"], r["name"], list(r.get("games") or DEFAULT_GAMES), r.get("key_check", ""),
                     r.get("join_code") or "")
                for r in self._get("teams", {"select": "*", "order": "id"})]

    def new_join_code(self, team_id: int) -> str:
        code = str(self._rpc("new_join_code", {"p_team": team_id}) or "")
        self.teams = self.list_teams()
        return code

    def team(self) -> Team | None:
        return next((t for t in self.teams if t.id == self.team_id), None)

    def set_team(self, team_id: int) -> None:
        if team_id not in self.ciphers:
            raise RepoError("이 팀 열쇠가 아직 없어요.")
        self.team_id = team_id

    def create_team(self, name: str) -> int:
        if not self.master:
            raise RepoError("총관리자만 팀을 만들 수 있어요.")
        key = new_key()
        c = Cipher(key)
        tid = int(self._rpc("create_team", {"p_name": name, "p_check": c.check_token(),
                                            "p_box": self.master.wrap(key), "p_master": self.master_check}))
        self.ciphers[tid] = c
        self.teams = self.list_teams()
        return tid

    def rename_team(self, team_id: int, name: str) -> None:
        self._rpc("rename_team", {"p_id": team_id, "p_name": name})
        self.teams = self.list_teams()

    def delete_team(self, team_id: int) -> None:
        self._rpc("delete_team", {"p_id": team_id})
        self.ciphers.pop(team_id, None)
        self.teams = self.list_teams()
        self._pick_team()

    def team_counts(self, teams: list | None = None) -> dict:
        """팀 id → (컴퓨터 수, 계정 수). 총관리자용."""
        pcs: dict = {}
        accs: dict = {}
        for r in self._get("pcs", {"select": "team_id"}):
            pcs[r["team_id"]] = pcs.get(r["team_id"], 0) + 1
        for r in self._get("accounts", {"select": "team_id"}):
            accs[r["team_id"]] = accs.get(r["team_id"], 0) + 1
        out = {}
        for t in (self.teams if teams is None else teams):
            out[t.id] = (pcs.get(t.id, 0), accs.get(t.id, 0))
        return out

    def _team_filter(self) -> dict:
        return {"team_id": f"eq.{self.team_id if self.team_id is not None else -1}"}

    def _enc(self, text: str) -> str:
        if self.cipher is None:
            raise RepoError("이 팀 열쇠가 풀려 있지 않아요. 프로그램을 다시 시작하세요.")
        return self.cipher.encrypt(text)

    def _dec(self, text: str) -> str:
        return self.cipher.decrypt(text) if self.cipher else ""

    # ------------------------------------------------------------------ 변환
    @staticmethod
    def _profile(r: dict) -> Profile:
        return Profile(id=r["id"], login=r.get("login", ""), display_name=r.get("display_name", ""),
                       role=r.get("role", "pending"), can_add_account=r.get("can_add_account", False),
                       can_edit_account=r.get("can_edit_account", False),
                       can_delete_account=r.get("can_delete_account", False),
                       can_edit_pc=r.get("can_edit_pc", False),
                       can_view_workplace=r.get("can_view_workplace", True),
                       can_view_accounts=r.get("can_view_accounts", True),
                       can_assign_team=r.get("can_assign_team", False),
                       can_control_pc=r.get("can_control_pc", False),
                       can_add_pc=r.get("can_add_pc", False),
                       can_delete_pc=r.get("can_delete_pc", False),
                       can_link_agent=r.get("can_link_agent", False),
                       teams=sorted(m["team_id"] for m in (r.get("team_members") or [])))

    def _account_payload(self, a: Account, encrypt: bool = True) -> dict:
        return {
            "id": a.id, "team_id": self.team_id, "version": a.version, "owner": a.owner, "contact": a.contact, "provider": a.provider,
            "login_id": a.login_id, "password": self._enc(a.password) if encrypt else a.password, "tag": a.tag,
            "mr_banned": a.mr_ban.banned, "mr_until": a.mr_ban.until,
            "pl_banned": a.pl_ban.banned, "pl_until": a.pl_ban.until,
            "withdrawn": a.withdrawn, "note": a.note, "worker_id": a.worker_id or "",
            "auth_blocked": a.auth_blocked, "other_bans": json.loads(bans_to_json(a.extra_bans)),
            "has_otp": a.has_otp, "fixed_pc": a.fixed_pc,
            "characters": [{"id": c.id, "game": c.game, "nickname": c.nickname, "level_job": c.level_job}
                           for c in a.characters if c.text()],
        }

    def _pc_payload(self, p: PC) -> dict:
        return {"id": p.id, "team_id": self.team_id, "version": p.version, "no": p.no, "name": p.name, "remote_t": p.remote_t,
                "anydesk_id": p.anydesk_id, "anydesk_pw": self._enc(p.anydesk_pw), "vpn": p.vpn,
                "ld_cloud": p.ld_cloud, "slot_count": p.slot_count, "note": p.note, "worker_id": p.worker_id or ""}

    # ------------------------------------------------------------------ 읽기
    def list_pcs(self) -> list[PC]:
        pcs = {}
        for r in self._get("pcs", {"select": "*", "order": "no", **self._team_filter()}):
            pcs[r["id"]] = PC(id=r["id"], no=r["no"], name=r["name"], remote_t=r["remote_t"],
                              anydesk_id=r["anydesk_id"], anydesk_pw=self._dec(r["anydesk_pw"]), vpn=r["vpn"],
                              ld_cloud=r["ld_cloud"], slot_count=r["slot_count"], note=r["note"],
                              version=r["version"], worker_id=r["worker_id"], slots=[None] * r["slot_count"],
                              uses=[""] * r["slot_count"], agent_settings=r.get("agent_settings") or {}, mac=r.get("mac") or "")
        for r in self._get("assignments", {"select": "pc_id,slot,account_id,game"}):
            p = pcs.get(r["pc_id"])
            if p and 1 <= r["slot"] <= len(p.slots):
                p.slots[r["slot"] - 1] = r["account_id"]
                p.uses[r["slot"] - 1] = r.get("game") or ""
        return list(pcs.values())

    def list_accounts(self) -> list[Account]:
        rows = self._get("accounts", {"select": "*,characters(*)", "order": "owner,provider,login_key",
                                      **self._team_filter()})
        accs = {}
        for r in rows:
            chars = sorted(r.get("characters") or [], key=lambda c: (c["game"], c["sort"], c["id"]))
            accs[r["id"]] = Account(
                id=r["id"], owner=r["owner"], contact=r["contact"], provider=r["provider"], login_id=r["login_id"],
                password=self._dec(r["password"]), tag=r["tag"], mr_ban=Ban(r["mr_banned"], r["mr_until"]),
                pl_ban=Ban(r["pl_banned"], r["pl_until"]), withdrawn=r["withdrawn"], note=r["note"],
                version=r["version"], worker_id=r["worker_id"],
                delete_requested_at=(r.get("delete_requested_at") or "")[:16].replace("T", " "),
                auth_blocked=r.get("auth_blocked", False), extra_bans=bans_from_json(r.get("other_bans")),
                has_otp=bool(r.get("has_otp", False)), fixed_pc=bool(r.get("fixed_pc", False)),
                delete_requested_by=r.get("delete_requested_by"),
                characters=[Character(c["game"], c["nickname"], c["level_job"], c["id"]) for c in chars])
        pcs = {r["id"]: r for r in self._get("pcs", {"select": "id,no,name", **self._team_filter()})}
        for r in self._get("assignments", {"select": "pc_id,slot,account_id,game"}):
            a, p = accs.get(r["account_id"]), pcs.get(r["pc_id"])
            if a and p:
                a.locations.append(Location(p["id"], p["no"], p["name"], r["slot"], r.get("game") or ""))
        return list(accs.values())

    def get_account(self, account_id: int) -> Account | None:
        return next((a for a in self.list_accounts() if a.id == account_id), None)

    def list_log(self, limit: int = 500) -> list[dict]:
        tid = self.team_id if self.team_id is not None else -1
        rows = self._get("audit_log", {"select": "at,actor,action,detail", "order": "id.desc", "limit": str(limit),
                                       "or": f"(team_id.eq.{tid},team_id.is.null)"})
        for r in rows:
            r["at"] = r["at"][:19].replace("T", " ")
        return rows

    def list_workers(self) -> list[Profile]:
        return [self._profile(r) for r in
                self._get("profiles", {"select": "*,team_members(team_id)", "order": "created_at"})
                if r.get("role") != "agent"]  # PC 실행기 계정은 사람 목록에서 뺀다

    def list_games(self) -> list[str]:
        if self.team_id is None:
            return list(DEFAULT_GAMES)
        rows = self._get("teams", {"select": "games", "id": f"eq.{self.team_id}"})
        games = list(rows[0].get("games") or []) if rows else []
        t = self.team()
        if t and games:
            t.games = games
        return games or list(DEFAULT_GAMES)

    def save_games(self, games: list[str]) -> None:
        self._rpc("set_games", {"p_team": self.team_id, "p": games})

    # ------------------------------------------------------------------ 시간표 (팀마다 한 줄, 서버 SQL의 '시간표' 부분)
    def load_schedule(self) -> dict:
        empty = {"sched": {}, "use_check": {}, "settings": {}, "parties": [], "runs": [], "backups": [], "updated_at": ""}
        if self.team_id is None:
            return empty
        rows = self._get("team_schedules", {"select": "sched,use_check,settings,parties,runs,updated_at",
                                            "team_id": f"eq.{self.team_id}"})
        out = dict(empty)
        if rows:
            out.update({k: v for k, v in rows[0].items() if v is not None})
        out["backups"] = self._get("team_schedule_backups", {"select": "id,made_at,note", "team_id": f"eq.{self.team_id}",
                                                             "order": "id.desc"})
        return out

    def save_schedule(self, sched: dict, note: str, run: dict | None = None) -> None:
        self._rpc("schedule_save", {"p_team": self.team_id, "p_sched": sched, "p_note": note or "", "p_run": run})

    def undo_schedule(self) -> str:
        return self._rpc("schedule_undo", {"p_team": self.team_id}) or ""

    def set_schedule_part(self, field: str, value, note: str = "") -> None:
        self._rpc("schedule_set", {"p_team": self.team_id, "p_field": field, "p": value, "p_note": note or ""})

    # 처리할 일: 처리 체크 {키: {by, at, tm}} (기존 관제탑과 같은 키)
    def load_schedule_checks(self) -> dict:
        if self.team_id is None:
            return {}
        rows = self._get("team_schedule_checks", {"select": "k,by_name,at,tm", "team_id": f"eq.{self.team_id}"})
        return {r["k"]: {"by": r.get("by_name") or "", "at": r.get("at") or "", "tm": r.get("tm") or ""} for r in rows}

    def set_schedule_check(self, key: str, done: bool, tm: str = "") -> None:
        self._rpc("schedule_check", {"p_team": self.team_id, "p_key": key, "p_done": bool(done), "p_tm": tm or ""})

    def last_change(self) -> int:
        if self.team_id is None:
            return 0
        return int(self._rpc("last_change", {"p_team": self.team_id}) or 0)

    def is_empty(self) -> bool:
        return not self._get("accounts", {"select": "id", "limit": "1", **self._team_filter()}) and \
            not self._get("pcs", {"select": "id", "limit": "1", **self._team_filter()})

    # ------------------------------------------------------------------ 쓰기
    def save_account(self, acc: Account, log: bool = True) -> int:
        if not acc.login_id.strip():
            raise RepoError("아이디를 입력하세요.")
        acc.id = int(self._rpc("save_account", {"p": self._account_payload(acc)}))
        acc.version += 1
        return acc.id

    def delete_account(self, account_id: int) -> None:
        """관리자는 바로 삭제, 근무자는 삭제 요청 (서버가 구분)."""
        self._rpc("delete_account", {"p_id": account_id})

    def approve_delete(self, account_id: int) -> None:
        self._rpc("approve_delete", {"p_id": account_id})

    def reject_delete(self, account_id: int) -> None:
        self._rpc("reject_delete", {"p_id": account_id})

    def save_pc(self, pc: PC, log: bool = True) -> int:
        pc.id = int(self._rpc("save_pc", {"p": self._pc_payload(pc)}))
        pc.version += 1
        return pc.id

    def delete_pc(self, pc_id: int) -> None:
        self._rpc("delete_pc", {"p_id": pc_id})

    def swap_pc_numbers(self, a_id: int, b_id: int) -> None:
        self._rpc("swap_pc_numbers", {"p_a": a_id, "p_b": b_id})

    def assign(self, pc_id: int, slot: int, account_id: int, game: str = "") -> None:
        """game: 이 자리에서 쓸 용도. 이미 같은 컴퓨터에 있는 계정도 다른 용도면 한 자리 더 넣을 수 있다."""
        self._rpc("assign_account", {"p_pc": pc_id, "p_slot": slot, "p_account": account_id, "p_game": game})

    # ---- 캐릭터 이미지 (현황판)
    def char_image_hashes(self) -> dict[int, str]:
        """볼 수 있는 캐릭터 이미지들의 {캐릭터 id: hash} (이미지 내용은 안 받음)."""
        return {r["character_id"]: r["hash"] for r in self._get("character_images", {"select": "character_id,hash"})}

    def char_images(self, ids: list[int]) -> dict[int, str]:
        """{캐릭터 id: base64 이미지}"""
        out = {}
        for k in range(0, len(ids), 40):
            part = ",".join(str(i) for i in ids[k:k + 40])
            for r in self._get("character_images", {"select": "character_id,image", "character_id": f"in.({part})"}):
                out[r["character_id"]] = r["image"]
        return out

    def set_char_image(self, char_id: int, image_b64: str) -> None:
        """'' = 지우기"""
        self._rpc("set_char_image", {"p_char": char_id, "p_image": image_b64 or ""})

    def set_slot_game(self, pc_id: int, slot: int, account_id: int, old: str, game: str) -> None:
        """자리의 용도(게임) 바꾸기. old: 화면에 보이던 용도 (그 사이 달라졌으면 서버가 거절)."""
        self._rpc("set_slot_game", {"p_pc": pc_id, "p_slot": slot, "p_account": account_id, "p_old": old, "p_game": game})

    def unassign(self, pc_id: int, slot: int, account_id: int | None = None, game: str | None = None) -> None:
        """account_id, game: 빼려는 계정과 용도 (그 사이 자리가 바뀌었으면 서버가 거절)."""
        self._rpc("unassign_slot", {"p_pc": pc_id, "p_slot": slot, "p_account": account_id, "p_game": game})

    def move(self, account_id: int, to_pc_id: int, to_slot: int, from_pc: int | None = None,
             from_slot: int | None = None) -> None:
        """from_pc, from_slot: 지금 자리 (한 계정이 여러 자리에 있을 수 있어서)."""
        self._rpc("move_account", {"p_account": account_id, "p_pc": to_pc_id, "p_slot": to_slot,
                                   "p_from_pc": from_pc, "p_from_slot": from_slot})

    def swap_slots(self, pc_id: int, a: int, b: int, acc_a: int | None, acc_b: int | None,
                   game_a: str = "", game_b: str = "") -> None:
        """한 컴퓨터 안에서 두 자리를 서로 바꾼다 (용도도 계정을 따라감).
        acc_*/game_*: 화면에 보이던 계정과 용도 (그 사이 달라졌으면 서버가 거절)."""
        self._rpc("swap_slots", {"p_pc": pc_id, "p_a": a, "p_b": b, "p_acc_a": acc_a, "p_acc_b": acc_b,
                                 "p_game_a": game_a, "p_game_b": game_b})

    def save_profile(self, p: Profile) -> None:
        self._rpc("save_profile", {"p": {
            "id": p.id, "display_name": p.display_name, "role": p.role,
            "can_add_account": p.can_add_account, "can_edit_account": p.can_edit_account,
            "can_delete_account": p.can_delete_account, "can_edit_pc": p.can_edit_pc,
            "can_view_workplace": p.can_view_workplace, "can_view_accounts": p.can_view_accounts,
            "can_assign_team": p.can_assign_team, "can_control_pc": p.can_control_pc,
            "can_add_pc": p.can_add_pc, "can_delete_pc": p.can_delete_pc,
            "can_link_agent": p.can_link_agent,
            "teams": list(p.teams)}})

    def bulk_import(self, accounts: list[Account], pcs: list[PC], links: list[tuple[int, int, int]]) -> int:
        """links: (pc_no, slot, accounts 리스트의 인덱스[, 용도]). 기존 데이터는 모두 지운다."""
        payload = {
            "accounts": [self._account_payload(a) for a in accounts],
            "pcs": [self._pc_payload(p) for p in pcs],
            "links": [{"pc_no": no, "slot": slot, "acc": idx, "game": (game or [""])[0]}
                      for no, slot, idx, *game in links],
        }
        return int(self._rpc("import_data", {"p_team": self.team_id, "p": payload}) or 0)

    # ------------------------------------------------------------------ PC 실행기 (LD CLOUD 실행기)
    @staticmethod
    def _agent(r: dict) -> Agent:
        seen = r.get("last_seen")
        ago = None
        if seen:
            try:
                t = datetime.fromisoformat(seen.replace("Z", "+00:00"))
                ago = (datetime.now(timezone.utc) - t).total_seconds()
            except ValueError:
                pass
        return Agent(user_id=r["user_id"], pc_id=r.get("pc_id"), team_id=r.get("team_id"), machine=r.get("machine", ""),
                     version=r.get("version", ""), public_key=r.get("public_key", ""),
                     last_seen=(seen or "")[:19].replace("T", " "), seconds_ago=ago,
                     state=r.get("state") or {}, devices=list(r.get("devices") or []))

    def list_agents(self) -> list[Agent]:
        return [self._agent(r) for r in self._get("agents", {"select": "*", "order": "machine"})]

    def link_agent(self, agent_id: str, pc_id: int | None) -> None:
        self._rpc("link_agent", {"p_agent": agent_id, "p_pc": pc_id})

    def forget_agent(self, agent_id: str) -> None:
        self._rpc("forget_agent", {"p_agent": agent_id})

    def send_command(self, pc_id: int, kind: str, arg: str = "") -> int:
        """arg: 명령에 붙는 값 (예: AMP 실행 → 어느 게임의 AMP)."""
        return int(self._rpc("send_pc_command", {"p_pc": pc_id, "p_kind": kind, "p_arg": arg or ""}))

    def set_agent_team(self, agent_id: str, team_id: int | None) -> None:
        self._rpc("set_agent_team", {"p_agent": agent_id, "p_team": team_id})

    def list_commands(self, pc_ids: list[int], limit: int = 200) -> list[dict]:
        if not pc_ids:
            return []
        ids = ",".join(str(i) for i in pc_ids)
        rows = self._get("pc_commands", {"select": "*", "pc_id": f"in.({ids})", "order": "id.desc",
                                         "limit": str(limit)})
        for r in rows:
            t0, t1, t2 = (_parse_time(r.get(k)) for k in ("created_at", "started_at", "finished_at"))
            r["pickup_s"] = (t1 - t0).total_seconds() if t0 and t1 else None   # 보낸 뒤 PC가 받기까지
            r["run_s"] = (t2 - t1).total_seconds() if t1 and t2 else None      # PC에서 실행한 시간
            for k in ("created_at", "started_at", "finished_at"):
                r[k] = _local_time(r.get(k))
        return rows

    def request_agent_restart(self, agent_id: str) -> None:
        """연결 안 된 실행기 다시 켜기 (다음 확인 때 켜지면서 새 버전으로 업데이트)."""
        self._rpc("request_agent_restart", {"p_agent": agent_id})

    def set_pc_mac(self, pc_id: int, mac: str) -> None:
        """컴퓨터에 실행기 MAC 고정 ('' = 지움)."""
        self._rpc("set_pc_mac", {"p_pc": pc_id, "p_mac": mac or ""})

    def set_agent_settings(self, pc_id: int, settings: dict) -> None:
        self._rpc("set_agent_settings", {"p_pc": pc_id, "p": settings})

    def sync_pc_creds(self) -> int:
        """연결된 PC 실행기에 그 컴퓨터 모든 자리 계정(1자리 = A, 2자리 = B, 3자리부터 번호)을 그 PC만 열 수 있게 잠가서 올린다.
        올린/지운 수. 예전 실행기는 3자리부터는 받아도 무시한다."""
        if not (self.me.is_admin or self.me.can("can_control_pc") or self.me.can("can_link_agent")) or not self.ciphers:
            return 0
        agents = [a for a in self.list_agents() if a.pc_id and a.public_key]
        if not agents:
            return 0
        pc_ids = ",".join(str(a.pc_id) for a in agents)
        pc_rows = self._get("pcs", {"select": "id,team_id,slot_count", "id": f"in.({pc_ids})"})
        pcs = {r["id"]: r["team_id"] for r in pc_rows}
        counts = {r["id"]: r.get("slot_count") or 2 for r in pc_rows}
        have = {(r["pc_id"], r["slot"]): r["fingerprint"]
                for r in self._get("pc_creds", {"select": "pc_id,slot,fingerprint", "pc_id": f"in.({pc_ids})"})}
        slots = {(r["pc_id"], r["slot"]): r["account_id"]
                 for r in self._get("assignments", {"select": "pc_id,slot,account_id", "pc_id": f"in.({pc_ids})"})}
        acc_ids = ",".join(str(a) for a in set(slots.values())) or "0"
        accs = {r["id"]: r for r in self._get("accounts", {
            "select": "id,team_id,provider,login_id,password,version", "id": f"in.({acc_ids})"})}
        n = 0
        # 자리가 비었는지는 작업장을 볼 수 있어야 안다. 못 보는 사람은 지우지 않는다 (올리기만)
        can_clear = self.me.is_admin or self.me.can("can_view_workplace")
        for ag in agents:
            team = pcs.get(ag.pc_id)
            cipher = self.ciphers.get(team)
            if cipher is None:
                continue
            # 자리 수만큼 + 자리 수를 줄였을 때 남은 예전 자리 (지우려고)
            all_slots = set(range(1, counts.get(ag.pc_id, 2) + 1)) | {s for (p, s) in have if p == ag.pc_id}
            for slot in sorted(all_slots):
                assigned = slots.get((ag.pc_id, slot))
                acc = accs.get(assigned)
                old = have.get((ag.pc_id, slot))
                try:
                    if acc is None and assigned is not None:
                        continue   # 자리에 계정은 있는데 나는 그 계정을 볼 권한이 없음 → 건드리지 않음 (지우면 안 됨)
                    if acc is None:
                        if old is not None and can_clear:
                            self._rpc("set_pc_creds", {"p_pc": ag.pc_id, "p_slot": slot, "p_sealed": "", "p_fp": ""})
                            n += 1
                        continue
                    fp = hashlib.sha256(f"{acc['id']}:{acc['version']}:{ag.public_key}".encode()).hexdigest()[:24]
                    if fp == old:
                        continue
                    body = json.dumps({"type": launcher_type(acc["provider"]), "id": acc["login_id"],
                                       "pw": cipher.decrypt(acc["password"])}, ensure_ascii=False).encode("utf-8")
                    self._rpc("set_pc_creds", {"p_pc": ag.pc_id, "p_slot": slot,
                                               "p_sealed": pc_seal(body, ag.public_key), "p_fp": fp})
                    n += 1
                except (RepoError, ValueError) as e:
                    logsetup.log.warning("PC 계정 올리기 실패 (%s, %s자리): %s", ag.pc_id, slot, e)
        return n


def _parse_time(v: str | None):
    if not v:
        return None
    try:
        return datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        return None


def _local_time(v: str | None) -> str:
    """서버 시각(UTC) → 이 PC 시각 'MM-DD HH:MM:SS'."""
    if not v:
        return ""
    try:
        return datetime.fromisoformat(v.replace("Z", "+00:00")).astimezone().strftime("%m-%d %H:%M:%S")
    except ValueError:
        return v[:19]
