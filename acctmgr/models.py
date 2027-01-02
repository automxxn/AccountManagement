"""데이터 모델과 상태 계산 규칙."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime

# 게임 종류: 관리자가 추가할 수 있다. 같은 리스트 객체를 고쳐서(set_games) 모든 화면이 같이 바뀌게 한다.
DEFAULT_GAMES = ("메랜", "플래닛")
GAMES: list[str] = list(DEFAULT_GAMES)
PROVIDERS = ("넥슨", "구글", "네이버")

# 계정 상태 5가지
STATUS_AVAILABLE = "사용가능"
STATUS_IN_USE = "사용중"
STATUS_BANNED = "정지"        # 모든 게임이 정지
STATUS_AUTH = "인증불가"       # 아이디/비번은 있지만 인증을 못 해서 못 씀 (탈퇴처럼 취급, 풀리면 다시 사용)
STATUS_WITHDRAWN = "탈퇴"


def set_games(games: list[str]) -> None:
    """게임 목록을 바꾼다. 순서는 관리자가 정한 그대로 (메랜/플래닛이 빠져 있으면 뒤에 다시 넣음)."""
    clean = []
    for g in [x.strip() for x in games] + list(DEFAULT_GAMES):
        if g and g not in clean:
            clean.append(g)
    GAMES[:] = clean


_PHONE = re.compile(r"(?<!\d)(02|0\d{2})[ .\-]*(\d{3,4})[ .\-]*(\d{4})(?!\d)")


def format_phone(text: str) -> str:
    """연락처를 010-1234-5678 형태로. 전화번호로 보이는 부분만 바꾸고 다른 글자(메모 등)는 그대로 둔다."""
    return _PHONE.sub(r"\1-\2-\3", (text or "").strip())


def norm_login(login_id: str) -> str:
    """중복 판단용 아이디 키: 앞뒤 공백과 대소문자를 무시한다."""
    return (login_id or "").strip().lower()


@dataclass
class Ban:
    banned: bool = False
    until: str = ""  # 해제 시각 'YYYY-MM-DD HH:MM' (예전 데이터는 'YYYY-MM-DD'), 비어 있으면 기한 없음

    def until_full(self) -> str:
        """비교용 'YYYY-MM-DD HH:MM'. 날짜만 있으면 그날 끝(23:59)까지 정지로 본다."""
        u = (self.until or "").strip()
        return u if len(u) > 10 else (u + " 23:59" if u else "")

    def active(self, now: str | None = None) -> bool:
        if not self.banned:
            return False
        if not self.until:
            return True
        return self.until_full() >= (now or datetime.now().strftime("%Y-%m-%d %H:%M"))

    def label(self, game: str) -> str:
        if not self.active():
            return ""
        return f"{game}정지" + (f"~{self.until}" if self.until else "")


_LEVEL_RE = re.compile(r"^\s*(\d+)\s*(.*?)\s*$")


def split_level_job(text: str) -> tuple[str, str]:
    """'104프리' → ('104', '프리'), '메렌육성용' → ('', '메렌육성용')"""
    m = _LEVEL_RE.match(text or "")
    return (m.group(1), m.group(2)) if m else ("", (text or "").strip())


def join_level_job(level: str, job: str) -> str:
    """('104', '프리') → '104 프리' (레벨과 직업 사이 띄어쓰기)"""
    return " ".join(x for x in ((level or "").strip(), (job or "").strip()) if x)


def norm_level_job(text: str) -> str:
    return join_level_job(*split_level_job(text))


@dataclass
class Character:
    game: str
    nickname: str = ""
    level_job: str = ""  # 저장 형식: '104 프리'
    id: int | None = None

    @property
    def level(self) -> str:
        return split_level_job(self.level_job)[0]

    @property
    def job(self) -> str:
        return split_level_job(self.level_job)[1]

    @property
    def lj(self) -> str:
        """화면 표시용 레벨/직업 ('104 프리')"""
        return norm_level_job(self.level_job)

    def text(self) -> str:
        return f"{self.nickname} {self.lj}".strip()


@dataclass
class Location:
    pc_id: int
    pc_no: int
    pc_name: str
    slot: int
    game: str = ""   # 이 자리에서 쓰는 용도(게임), '' = 아직 안 정함

    def text(self) -> str:
        return f"{self.pc_no}번 컴퓨터 {self.slot}자리"


@dataclass
class Account:
    id: int | None = None
    owner: str = ""
    contact: str = ""
    provider: str = "넥슨"
    login_id: str = ""
    password: str = ""
    tag: str = ""  # 메월코드
    mr_ban: Ban = field(default_factory=Ban)
    pl_ban: Ban = field(default_factory=Ban)
    extra_bans: dict = field(default_factory=dict)  # 추가한 게임의 정지 {게임: Ban}
    withdrawn: bool = False
    auth_blocked: bool = False  # 인증불가
    has_otp: bool = False       # 우리가 OTP를 갖고 있음
    fixed_pc: bool = False      # 지정PC로 갖고 있음
    note: str = ""
    characters: list[Character] = field(default_factory=list)
    version: int = 0
    worker_id: str | None = None  # 담당 근무자 (클라우드)
    delete_requested_at: str = ""          # 근무자가 삭제 요청한 시각 (관리자 승인 대기)
    delete_requested_by: str | None = None
    # 조회 시 채워짐. 한 계정을 같은 컴퓨터의 여러 자리에 용도(게임)를 다르게 해서 넣을 수 있다.
    locations: list[Location] = field(default_factory=list)

    @property
    def location(self) -> Location | None:
        """대표 자리 (가장 앞 번호). 어디에도 없으면 None."""
        return min(self.locations, key=lambda x: (x.pc_no, x.slot)) if self.locations else None

    def location_text(self) -> str:
        """'6번 컴퓨터 2자리', 여러 자리면 '6번 컴퓨터 1자리(메랜) · 3자리(어스)'"""
        locs = sorted(self.locations, key=lambda x: (x.pc_no, x.slot))
        if len(locs) <= 1:
            return locs[0].text() if locs else ""
        out, last = [], None
        for x in locs:
            use = f"({x.game or '용도 미정'})"
            out.append((f"{x.slot}자리" if x.pc_no == last else x.text()) + use)
            last = x.pc_no
        return " · ".join(out)

    @property
    def uses(self) -> list[str]:
        """들어 있는 자리들의 용도 (자리 순서, 안 정했으면 '')."""
        return [x.game for x in sorted(self.locations, key=lambda x: (x.pc_no, x.slot))]

    def chars(self, game: str) -> list[Character]:
        """그 게임의 캐릭터 목록. 맨 앞이 대표 캐릭터."""
        return [c for c in self.characters if c.game == game and c.text()]

    def main(self, game: str) -> Character | None:
        cs = self.chars(game)
        return cs[0] if cs else None

    def set_chars(self, game: str, chars: list[Character]) -> None:
        """그 게임의 캐릭터를 통째로 바꾼다 (chars[0]이 대표). 저장 순서는 게임 목록 순서."""
        by_game = {g: [c for c in self.characters if c.game == g] for g in {c.game for c in self.characters}}
        by_game[game] = list(chars)
        order = list(GAMES) + [g for g in by_game if g not in GAMES]
        self.characters = [c for g in order for c in by_game.get(g, [])]

    def ban(self, game: str) -> Ban:
        if game == "메랜":
            return self.mr_ban
        if game == "플래닛":
            return self.pl_ban
        return self.extra_bans.get(game) or Ban()

    def set_ban(self, game: str, ban: Ban) -> None:
        if game == "메랜":
            self.mr_ban = ban
        elif game == "플래닛":
            self.pl_ban = ban
        elif ban.banned:
            self.extra_bans[game] = ban
        else:
            self.extra_bans.pop(game, None)

    def char_summary(self, game: str) -> str:
        cs = self.chars(game)
        if len(cs) <= 1:
            return cs[0].text() if cs else ""
        return f"{cs[0].text()} (대표) 외 {len(cs) - 1}개"

    def main_char(self) -> str:
        """작업장 카드에 보일 한 줄: 게임별 대표 캐릭터."""
        parts = []
        for game in GAMES:
            m = self.main(game)
            if m:
                more = len(self.chars(game)) - 1
                parts.append(f"[{game}] {m.text()}" + (f" 외 {more}" if more else ""))
        return "  ".join(parts)

    def ban_note(self, game: str) -> str:
        """그 게임이 지금 정지면 '메랜 정지 중 (~2026-12-20)' / '메랜 정지 중 (기한 없음)', 아니면 ''."""
        b = self.ban(game) if game else None
        if b is None or not b.active():
            return ""
        return f"{game} 정지 중 (" + (f"~{b.until}" if b.until else "기한 없음") + ")"

    def banned_uses(self) -> list[str]:
        """자리에 넣어 둔 용도(게임) 가운데 지금 정지된 게임들 → 용도를 바꿔야 하는 것."""
        out = []
        for g in self.uses:
            if g and g not in out and self.ban(g).active():
                out.append(g)
        return out

    def ban_labels(self) -> list[str]:
        return [lab for g in GAMES if (lab := self.ban(g).label(g))]

    @property
    def all_banned(self) -> bool:
        """모든 게임이 정지 (게임이 추가되고 그 게임은 정지가 아니면 False)."""
        return bool(GAMES) and all(self.ban(g).active() for g in GAMES)

    both_banned = all_banned  # 예전 이름

    @property
    def status(self) -> str:
        """계정 상태 5가지: 탈퇴 / 인증불가 / 정지(모든 게임) / 사용중 / 사용가능."""
        if self.withdrawn:
            return STATUS_WITHDRAWN
        if self.auth_blocked:
            return STATUS_AUTH
        if self.all_banned:
            return STATUS_BANNED
        return STATUS_IN_USE if self.location else STATUS_AVAILABLE

    @property
    def delete_requested(self) -> bool:
        return bool(self.delete_requested_at)

    @property
    def assignable(self) -> bool:
        """빈 자리에 넣을 수 있는지: 자리에 없고, 탈퇴/인증불가/모든 게임 정지/삭제 요청이 아님."""
        return not self.locations and self.usable

    @property
    def usable(self) -> bool:
        """자리에 넣어도 되는 상태인지 (이미 어떤 자리에 있는지는 안 따짐)."""
        return not (self.withdrawn or self.auth_blocked or self.all_banned or self.delete_requested)

    @property
    def owner_key(self) -> str:
        """명의자 규칙에 쓰는 기준: 명의자 이름, 없으면 연락처. 둘 다 없으면 규칙 적용 안 함."""
        return (self.owner or "").strip() or format_phone(self.contact)

    def search_text(self) -> str:
        phone = format_phone(self.contact)
        parts = [self.owner, self.contact, phone, phone.replace("-", ""), self.provider, self.login_id, self.tag, self.note]
        parts += [c.text() for c in self.characters]
        return " ".join(parts).lower()


@dataclass
class PC:
    id: int | None = None
    no: int = 0
    name: str = ""
    remote_t: str = ""
    anydesk_id: str = ""
    anydesk_pw: str = ""
    vpn: str = ""
    ld_cloud: str = ""
    slot_count: int = 2
    note: str = ""
    version: int = 0
    worker_id: str | None = None  # 담당 근무자 (클라우드)
    slots: list[int | None] = field(default_factory=list)  # 자리별 account id
    uses: list[str] = field(default_factory=list)          # 자리별 용도(게임), slots와 같은 순서
    agent_settings: dict = field(default_factory=dict)  # LD CLOUD 실행기 설정 (클라우드)
    mac: str = ""          # 이 컴퓨터로 고정된 실행기 PC의 MAC ('' = 아직 안 정함)

    def title(self) -> str:
        return f"{self.no}. {self.name}".strip()


PERMS = (
    ("can_view_workplace", "작업장 보기"),
    ("can_view_accounts", "계정 보기"),
    ("can_add_account", "계정 추가"),
    ("can_edit_account", "계정 정보 수정"),
    ("can_delete_account", "계정 삭제"),
    ("can_add_pc", "컴퓨터 추가"),
    ("can_edit_pc", "컴퓨터 수정"),
    ("can_delete_pc", "컴퓨터 삭제"),
    ("can_control_pc", "PC 조종"),
    ("can_link_agent", "실행기 연결"),
)
# 관리자는 맡은 팀에서 항상 할 수 있는 것 (근무자에게만 켜고 끔)
ADMIN_ALWAYS = ("can_add_pc", "can_delete_pc", "can_link_agent")

ROLES = {"super": "총관리자", "admin": "관리자", "worker": "근무자", "pending": "승인 대기"}


@dataclass
class Team:
    id: int
    name: str
    games: list[str] = field(default_factory=list)
    key_check: str = ""
    join_code: str = ""   # 팀 실행 코드 (PC 실행기를 처음 켤 때 입력)


@dataclass
class Profile:
    """권한 단계: 총관리자(super, 전부) > 관리자(admin, 맡은 팀들 + 켜 준 권한) > 근무자(worker, 팀 1개 + 켜 준 권한)."""
    id: str | None = None
    login: str = ""
    display_name: str = "관리자"
    role: str = "super"  # 이 PC에만 저장(로컬)할 때는 혼자 쓰므로 총관리자
    can_add_account: bool = True
    can_edit_account: bool = True
    can_delete_account: bool = True
    can_edit_pc: bool = True
    can_view_workplace: bool = True
    can_view_accounts: bool = True
    can_assign_team: bool = False   # 관리자만: 가입 승인과 팀 배정
    can_control_pc: bool = True     # LD CLOUD 실행기에 명령 보내기 (로컬은 혼자라 켬)
    can_add_pc: bool = True         # 컴퓨터 추가 (관리자는 항상)
    can_delete_pc: bool = True      # 컴퓨터 삭제 (관리자는 항상)
    can_link_agent: bool = True     # 연결 대기 실행기 보기·연결(MAC 고정)·지우기 (관리자는 항상)
    teams: list[int] = field(default_factory=list)  # 속한 팀 (근무자 1개, 관리자 여러 개)

    @property
    def is_super(self) -> bool:
        return self.role == "super"

    @property
    def is_admin(self) -> bool:
        """관리자 일(근무자 관리, 삭제 승인, 게임 종류, 컴퓨터 추가/삭제)을 할 수 있는지: 총관리자 또는 관리자."""
        return self.role in ("super", "admin")

    def can(self, perm: str) -> bool:
        if self.is_super:
            return True
        if self.role == "admin" and perm in ADMIN_ALWAYS:
            return True
        return self.role in ("admin", "worker") and bool(getattr(self, perm, False))


MAX_PER_OWNER = 2  # 같은 명의자 계정은 작업장 전체에서 최대 2개, 그리고 같은 컴퓨터에만


def owner_rule_violation(acc: Account, target_pc_id: int, accounts: list[Account]) -> str | None:
    """acc를 target_pc_id 컴퓨터에 넣으면 명의자 규칙을 어기는지. 어기면 이유, 괜찮으면 None.

    규칙: 같은 명의자 계정은 작업장 전체에 최대 2개까지, 그리고 그 2개는 같은 컴퓨터에 있어야 한다.
    이미 그 컴퓨터에 들어 있는 계정은 따지지 않는다 (용도만 다르게 한 자리 더 쓰는 것이라 계정이 늘지 않음).
    """
    key = acc.owner_key
    if not key or any(x.pc_id == target_pc_id for x in acc.locations):
        return None
    others = [a for a in accounts if a.id != acc.id and a.location and a.owner_key == key]
    if len(others) >= MAX_PER_OWNER:
        where = ", ".join(sorted({f"{a.location.pc_no}번" for a in others}))
        return f"명의자 '{key}'의 계정이 이미 {len(others)}개 들어가 있어요({where} 컴퓨터). 같은 명의 계정은 최대 {MAX_PER_OWNER}개까지예요."
    for a in others:
        if a.location.pc_id != target_pc_id:
            return (f"명의자 '{key}'의 계정이 이미 {a.location.pc_no}번 컴퓨터에 있어요. "
                    f"같은 명의 계정은 같은 컴퓨터에만 넣을 수 있어요.")
    return None


def place_violation(acc: Account, game: str, target_pc_id: int, accounts: list[Account]) -> str | None:
    """acc를 target_pc_id 컴퓨터에 game 용도로 (한 자리 더) 넣을 수 없는 이유. 괜찮으면 None.

    같은 계정은 한 컴퓨터 안에서만, 용도가 서로 다를 때만 여러 자리에 넣을 수 있다.
    """
    for x in acc.locations:
        if x.pc_id != target_pc_id:
            return f"이 계정은 이미 {x.text()}에 있어요. 같은 계정은 한 컴퓨터에만 넣을 수 있어요."
        if not x.game:
            return f"먼저 {x.slot}자리의 용도를 정해 주세요."
        if x.game == game:
            return f"이미 {x.slot}자리에서 '{game}'(으)로 쓰고 있어요."
    return owner_rule_violation(acc, target_pc_id, accounts)


# ---------------------------------------------------------------- PC 실행기 (LD CLOUD 실행기)
AGENT_KINDS = {"start": "시작", "restart": "재시작", "close": "종료", "login_a": "A 로그인", "login_b": "B 로그인",
               "stop": "중지", "amp_run": "AMP 실행", "amp_stop": "AMP 종료", "map_run": "MAP 실행",
               "map_stop": "MAP 종료", "amp_folder": "AMP 폴더 열기", "map_folder": "MAP 폴더 열기",
               "amp_clear": "AMP 경로 지우기", "map_clear": "MAP 경로 지우기", "reload_devices": "기기 목록 다시 읽기",
               "find_ld": "LD CLOUD 위치 찾기", "restart_agent": "실행기 다시 켜기", "amp_find": "AMP 모두 찾기",
               "window_show": "실행기 창 열기", "window_hide": "실행기 창 트레이로",
               "memreduct_run": "Mem Reduct 실행", "memreduct_clean": "메모리 정리", "memreduct_stop": "Mem Reduct 종료",
               "login_slot": "자리 로그인", "msw_run": "MSW 실행", "msw_stop": "MSW 종료", "msw_login": "MSW 로그인",
               "msi_stop": "MSI 종료",
               "pc_reboot": "PC 재부팅", "set_wallpaper": "바탕화면 만들기"}
COMMAND_STATUS = {"queued": "기다리는 중", "running": "실행 중", "done": "완료", "failed": "실패", "cancelled": "취소됨"}
ONLINE_SECONDS = 90  # 마지막 연락이 이보다 오래되면 꺼진 것으로 본다


@dataclass
class Agent:
    user_id: str
    pc_id: int | None = None
    team_id: int | None = None    # 이 실행기가 속한 팀 (연결 대기를 팀별로)
    machine: str = ""
    version: str = ""
    public_key: str = ""
    last_seen: str = ""           # 'YYYY-MM-DD HH:MM:SS' (UTC)
    seconds_ago: float | None = None
    state: dict = field(default_factory=dict)
    devices: list = field(default_factory=list)

    @property
    def online(self) -> bool:
        return self.seconds_ago is not None and self.seconds_ago < ONLINE_SECONDS

    @property
    def mac(self) -> str:
        """실행기가 알려 준 그 PC의 대표 MAC ('' = 예전 실행기라 모름)."""
        return norm_mac((self.state or {}).get("mac"))

    @property
    def public_ip(self) -> str:
        """실행기가 알려 준 그 PC의 공인 IP ('' = 아직 모름 / 예전 실행기)."""
        v = (self.state or {}).get("public_ip")
        return v.strip() if isinstance(v, str) else ""

    @property
    def macs(self) -> list[str]:
        out = [self.mac] if self.mac else []
        for m in (self.state or {}).get("macs") or []:
            m = norm_mac(m)
            if m and m not in out:
                out.append(m)
        return out


def norm_mac(m) -> str:
    """'aa:bb:cc:dd:ee:ff' → 'AA-BB-CC-DD-EE-FF' (아니면 '')."""
    x = "".join(c for c in str(m or "").upper() if c in "0123456789ABCDEF")
    return "-".join(x[i:i + 2] for i in range(0, 12, 2)) if len(x) == 12 else ""


def launcher_type(provider: str) -> str:
    """계정 유형 → 실행기 로그인 유형 (넥슨ID / 네이버 / 구글)."""
    p = (provider or "").strip()
    if "구글" in p or p.lower().startswith("google"):
        return "구글"
    if "네이버" in p or p.lower().startswith("naver"):
        return "네이버"
    return "넥슨ID"
