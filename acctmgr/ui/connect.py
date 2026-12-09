"""시작 흐름: 연결 방식 선택 → (클라우드) 로그인 → 열쇠 풀기 (총관리자: 팀 암호, 나머지: 개인 열쇠)."""
from __future__ import annotations

from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
    QProgressBar, QRadioButton, QVBoxLayout, QWidget,
)

from .. import logsetup
from ..cloud import CloudRepository, KeyChangeUnclear, NeedPassword
from ..crypto import protect_key, unprotect_key
from ..db import Repository, RepoError
from ..defaults import built_in
from .bg import bg
from .common import T, button, muted, px

SETTINGS = ("AccountManagement", "AccountManagement")
OLD_SETTINGS = ("계정관리", "계정관리")  # 이름을 바꾸기 전 설정


def settings() -> QSettings:
    s = QSettings(*SETTINGS)
    if not s.allKeys():
        old = QSettings(*OLD_SETTINGS)
        for k in old.allKeys():
            s.setValue(k, old.value(k))
    return s


class ConnectionDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("연결 설정")
        self.resize(520, 300)
        s = settings()
        self.local = QRadioButton("이 PC에만 저장 (혼자 사용)")
        self.cloud = QRadioButton("클라우드 (여러 명이 같이 사용)")
        (self.cloud if s.value("mode", "local") == "cloud" else self.local).setChecked(True)
        self.url = QLineEdit(s.value("url", ""))
        self.url.setPlaceholderText("https://xxxx.supabase.co")
        self.key = QLineEdit(s.value("anon_key", ""))
        self.key.setPlaceholderText("anon public 키")
        form = QFormLayout()
        form.addRow("Project URL", self.url)
        form.addRow("anon 키", self.key)
        self.cloud_box = QWidget()
        self.cloud_box.setLayout(form)
        self.cloud.toggled.connect(self.cloud_box.setEnabled)
        self.cloud_box.setEnabled(self.cloud.isChecked())
        box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        box.button(QDialogButtonBox.Ok).setText("확인")
        box.button(QDialogButtonBox.Cancel).setText("취소")
        box.accepted.connect(self._ok)
        box.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(self.local)
        lay.addWidget(self.cloud)
        lay.addWidget(self.cloud_box)
        hint = muted("URL과 키는 관리자에게 받으세요. (Supabase 프로젝트 → Settings → API)")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        lay.addStretch(1)
        lay.addWidget(box)

    def _ok(self) -> None:
        s = settings()
        if self.cloud.isChecked():
            url, key = self.url.text().strip(), self.key.text().strip()
            if not url.startswith("https://") or not key:
                QMessageBox.warning(self, "확인 필요", "Project URL(https://로 시작)과 anon 키를 입력하세요.")
                return
            s.setValue("mode", "cloud")
            s.setValue("url", url)
            s.setValue("anon_key", key)
        else:
            s.setValue("mode", "local")
        self.accept()


def _token_key(url: str) -> str:
    return "refresh_token/" + url


def save_auto_login(url: str, refresh_token: str | None) -> None:
    """자동 로그인이 켜져 있으면 로그인 유지 토큰을 이 PC의 Windows 계정으로 잠가서 저장한다."""
    s = settings()
    if refresh_token and s.value("auto_login", False, type=bool):
        s.setValue(_token_key(url), protect_key(refresh_token.encode("utf-8")))


def clear_auto_login(url: str) -> None:
    s = settings()
    s.setValue("auto_login", False)
    s.remove(_token_key(url))


def stored_token(url: str) -> str | None:
    s = settings()
    if not s.value("auto_login", False, type=bool):
        return None
    raw = s.value(_token_key(url), "")
    data = unprotect_key(raw) if raw else None
    return data.decode("utf-8") if data else None


class LoginDialog(QDialog):
    def __init__(self, repo: CloudRepository, parent=None, message: str = ""):
        super().__init__(parent)
        self.repo = repo
        self.setWindowTitle("로그인")
        self.resize(px(420), px(280))
        s = settings()
        self.login = QLineEdit(s.value("last_login", ""))
        self.pw = QLineEdit()
        self.pw.setEchoMode(QLineEdit.Password)
        self.name = QLineEdit()
        self.name.setPlaceholderText("변경 기록에 보일 이름")
        self.pw2 = QLineEdit()
        self.pw2.setEchoMode(QLineEdit.Password)
        self.auto = QCheckBox("자동 로그인 (다음부터 이 PC에서는 바로 로그인)")
        self.auto.setChecked(s.value("auto_login", True, type=bool))
        form = QFormLayout()
        form.addRow("아이디", self.login)
        form.addRow("비밀번호", self.pw)
        self.name_label, self.pw2_label = QLabel("이름"), QLabel("비밀번호 확인")
        form.addRow(self.name_label, self.name)
        form.addRow(self.pw2_label, self.pw2)
        form.addRow("", self.auto)

        # 아래 버튼 줄: [연결 설정] ……… [☐ 가입 요청] [로그인] [종료]
        self.signup = QCheckBox("가입 요청")
        self.signup.setObjectName("checkButton")
        self.signup.setCursor(Qt.PointingHandCursor)
        self.signup.setToolTip("처음 사용하면 체크하고 이름과 비밀번호 확인을 입력하세요")
        self.signup.toggled.connect(self._toggle)
        self.ok_btn = button("로그인", "primary", self._go)
        self.ok_btn.setDefault(True)
        btns = QHBoxLayout()
        if not built_in():  # 배포용 exe에는 연결 정보가 들어 있어서 연결 설정이 필요 없다
            btns.addWidget(button("연결 설정", "", self._connection))
        btns.addStretch(1)
        btns.addWidget(self.signup)
        btns.addWidget(self.ok_btn)
        btns.addWidget(button("종료", "", self.reject))

        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(20), px(16), px(20), px(16))
        if message:
            m = QLabel(message)
            m.setWordWrap(True)
            m.setStyleSheet(f"color:{T('danger')};")
            lay.addWidget(m)
        lay.addLayout(form)
        lay.addStretch(1)
        lay.addLayout(btns)
        self._toggle(False)
        (self.pw if self.login.text() else self.login).setFocus()

    def _connection(self) -> None:
        if ConnectionDialog(self).exec():
            self.done(2)  # 설정이 바뀌었으니 처음부터 다시

    def _toggle(self, on: bool) -> None:
        for w in (self.name, self.pw2, self.name_label, self.pw2_label):
            w.setVisible(on)
        self.ok_btn.setText("가입 요청 보내기" if on else "로그인")

    def _go(self) -> None:
        login, pw = self.login.text().strip(), self.pw.text()
        if not login or not pw:
            QMessageBox.warning(self, "확인 필요", "아이디와 비밀번호를 입력하세요.")
            return
        s = settings()
        s.setValue("auto_login", self.auto.isChecked())
        if not self.auto.isChecked():
            clear_auto_login(self.repo.url)
        try:
            if self.signup.isChecked():
                if pw != self.pw2.text():
                    QMessageBox.warning(self, "확인 필요", "비밀번호 확인이 달라요.")
                    return
                if not self.name.text().strip():
                    QMessageBox.warning(self, "확인 필요", "이름을 입력하세요.")
                    return
                self.repo.sign_up(login, pw, self.name.text())
            else:
                self.repo.sign_in(login, pw)
        except RepoError as e:
            QMessageBox.warning(self, "로그인 실패", str(e))
            return
        s.setValue("last_login", login)
        self.accept()


class AutoLoginDialog(QDialog):
    """저장된 정보로 잠깐(1초) 뒤에 자동 로그인. 그 사이 '직접 로그인'을 누르면 멈춘다."""

    WAIT_MS = 1000

    def __init__(self, repo: CloudRepository, token: str, parent=None):
        super().__init__(parent)
        self.repo = repo
        self.token = token
        self.error = ""
        self.setWindowTitle("자동 로그인")
        self.resize(px(380), px(150))
        who = settings().value("last_login", "") or "저장된 계정"
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(20), px(16), px(20), px(16))
        self.msg = QLabel(f"<b>{who}</b> 계정으로 자동 로그인할게요…")
        lay.addWidget(self.msg)
        self.bar = QProgressBar()
        self.bar.setRange(0, self.WAIT_MS)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(px(6))
        lay.addWidget(self.bar)
        lay.addStretch(1)
        row = QHBoxLayout()
        row.addStretch(1)
        self.cancel_btn = button("직접 로그인", "", self.reject, "자동 로그인을 멈추고 로그인 창을 열어요")
        row.addWidget(self.cancel_btn)
        lay.addLayout(row)
        self._t = 0
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(50)

    def _tick(self) -> None:
        self._t += 50
        self.bar.setValue(min(self._t, self.WAIT_MS))
        if self._t >= self.WAIT_MS:
            self.timer.stop()
            self.cancel_btn.setEnabled(False)
            self.msg.setText("로그인 중…")
            QApplication.processEvents()
            try:
                self.repo.sign_in_with_token(self.token)
            except RepoError as e:
                self.error = str(e)
                self.reject()
                return
            self.accept()

    def reject(self) -> None:
        self.timer.stop()
        super().reject()


class PassphraseDialog(QDialog):
    def __init__(self, create: bool, parent=None):
        super().__init__(parent)
        self.create = create
        self.setWindowTitle("팀 암호 정하기" if create else "팀 암호 입력")
        self.resize(420, 220)
        self.p1 = QLineEdit()
        self.p1.setEchoMode(QLineEdit.Password)
        self.p2 = QLineEdit()
        self.p2.setEchoMode(QLineEdit.Password)
        form = QFormLayout()
        form.addRow("팀 암호", self.p1)
        if create:
            form.addRow("한 번 더", self.p2)
        text = ("계정 비번은 팀마다 다른 열쇠로 잠가서 클라우드에 올리고, 그 열쇠들은 이 팀 암호로 잠가 둬요.\n"
                "팀 암호는 총관리자만 알면 돼요. 관리자와 근무자는 입력하지 않아요.\n"
                "잃어버리면 저장된 비번을 풀 수 없으니 꼭 따로 적어두세요. (8자 이상)") if create else \
            ("총관리자 팀 암호를 처음 한 번만 입력하세요.\n"
             "입력하면 다음부터는 어느 PC에서든 아이디·비밀번호만으로 들어가요.")
        hint = muted(text)
        hint.setWordWrap(True)
        box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        box.button(QDialogButtonBox.Ok).setText("확인")
        box.button(QDialogButtonBox.Cancel).setText("종료")
        box.accepted.connect(self._ok)
        box.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(hint)
        lay.addLayout(form)
        lay.addWidget(box)

    def _ok(self) -> None:
        if self.create and (len(self.p1.text()) < 8 or self.p1.text() != self.p2.text()):
            QMessageBox.warning(self, "확인 필요", "8자 이상으로 정하고, 두 칸을 똑같이 입력하세요.")
            return
        if not self.p1.text():
            return
        self.accept()

    def value(self) -> str:
        return self.p1.text()


# ---------------------------------------------------------------- 팀 암호 열쇠를 이 PC에 저장 (Windows 계정으로 잠금)
# team_key = 지금 쓰는 열쇠, team_key_new = 팀 암호를 바꾸는 중인 새 열쇠 (서버에서 바뀐 게 확인되면 team_key로 옮김)
def _read_key(name: str) -> bytes | None:
    stored = settings().value(name, "")
    try:
        return unprotect_key(stored) if stored else None
    except (OSError, ValueError):
        return None


def _write_key(name: str, key: bytes) -> bool:
    """저장하고, 디스크에 써졌는지 + 다시 풀어서 똑같은지까지 확인."""
    try:
        s = settings()
        s.setValue(name, protect_key(key))
        s.sync()
        return s.status() == QSettings.NoError and _read_key(name) == key
    except (OSError, ValueError):
        return False


def save_new_team_key(url: str, key: bytes) -> None:
    """팀 암호를 바꾸기 직전: 새 열쇠를 지금 열쇠와 따로 저장. 저장이 안 되면 바꾸지 않게 오류."""
    if not _write_key("team_key_new/" + url, key):
        raise RepoError("새 열쇠를 이 PC에 저장하지 못해서 멈췄어요. 바뀐 것은 없어요.")


def confirm_new_team_key(url: str, key: bytes) -> bool:
    """서버에서 바뀐 게 확인된 뒤: 새 열쇠를 지금 열쇠로. 저장이 안 되면 team_key_new를 남겨 둔다 (다음에 그걸로 열림)."""
    if not _write_key("team_key/" + url, key):
        return False
    settings().remove("team_key_new/" + url)
    return True


def _unlock_super(repo: CloudRepository) -> bool:
    """총관리자: 모든 팀 열쇠를 연다. 아이디·비밀번호로 로그인했으면 그 비밀번호로 열리고,
    팀 암호는 처음 한 번(로그인 비밀번호로 잠근 사본이 아직 없을 때)만 물어본다."""
    pw = repo.take_login_password()
    ok = _open_super_key(repo, pw)
    if ok and not pw and not repo.has_login_unlock():
        pw = _ask_login_password_once(repo)
    if ok and pw:
        try:
            repo.save_login_unlock(pw)   # 다음부터 어느 PC에서든 아이디·비밀번호만으로 열리게
        except RepoError as e:
            logsetup.log.warning("총관리자 로그인 열쇠 저장 실패: %s", e)
    return ok


def _ask_login_password_once(repo: CloudRepository) -> str | None:
    """자동 로그인이라 비밀번호를 모를 때 한 번만: 로그인 비밀번호를 받아 다른 PC에서도 팀 암호 없이 열리게 한다.
    취소하면 이 PC에서는 다시 묻지 않는다 (나중에 비밀번호로 로그인하면 그때 저장됨)."""
    s = settings()
    skip_key = "super_pw_ask_skipped/" + repo.url
    if s.value(skip_key, False, type=bool):
        return None
    while True:
        dlg = QDialog()
        dlg.setWindowTitle("로그인 비밀번호 확인")
        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel("다른 PC에서도 <b>팀 암호 없이 아이디·비밀번호만으로</b> 들어갈 수 있게,<br>"
                             "총관리자 로그인 비밀번호를 한 번만 입력해 주세요."))
        edit = QLineEdit()
        edit.setEchoMode(QLineEdit.Password)
        edit.setPlaceholderText("로그인 비밀번호")
        lay.addWidget(edit)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Cancel).setText("나중에")
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)
        if not dlg.exec() or not edit.text():
            s.setValue(skip_key, True)
            return None
        try:
            if repo.check_login_password(edit.text()):
                return edit.text()
        except RepoError as e:
            QMessageBox.warning(None, "로그인 비밀번호", str(e))
            return None
        QMessageBox.warning(None, "로그인 비밀번호", "비밀번호가 맞지 않아요.")


def _open_super_key(repo: CloudRepository, pw: str | None) -> bool:
    s = settings()
    store_key = "team_key/" + repo.url
    info = repo.team_key_info()
    if info is None:
        dlg = PassphraseDialog(create=True)
        if not dlg.exec():
            return False
        key = repo.create_team_key(dlg.value())
        s.setValue(store_key, protect_key(key))
        return True
    key = _read_key(store_key)
    if key and repo.unlock(key):
        return True
    # 로그인 비밀번호로 잠가 둔 사본으로 연다 (다른 PC, 서버 주소가 바뀐 경우 등)
    if pw:
        key = repo.unlock_with_login(pw)
        if key:
            s.setValue(store_key, protect_key(key))
            return True
    # 팀 암호를 바꾸다가 답을 못 받고 꺼졌지만 서버에서는 바뀐 경우: 그때 저장해 둔 새 열쇠로 연다
    new = _read_key("team_key_new/" + repo.url)
    if new and repo.unlock(new):
        confirm_new_team_key(repo.url, new)
        return True
    # 서버 주소가 바뀐 경우: 이 PC에 예전 주소로 저장해 둔 열쇠로 연다
    for name in s.allKeys():
        if name.startswith("team_key/") and name != store_key:
            key = _read_key(name)
            if key and repo.unlock(key):
                s.setValue(store_key, protect_key(key))
                return True
    # 자동 로그인이라 비밀번호를 모르면: 팀 암호 대신 비밀번호로 다시 로그인하게 한다
    if not pw and repo.has_login_unlock():
        raise NeedPassword("이 PC에서는 처음이라 비밀번호로 한 번 로그인해야 해요.")
    while True:
        dlg = PassphraseDialog(create=False)
        if not dlg.exec():
            return False
        key = repo.unlock_with_passphrase(dlg.value())
        if key:
            s.setValue(store_key, protect_key(key))
            return True
        QMessageBox.warning(None, "팀 암호", "팀 암호가 맞지 않아요.")


class ChangePassphraseDialog(QDialog):
    """총관리자: 팀 암호를 새로 정하기 (지금 암호를 몰라도, AM이 열려 있으면 바꿀 수 있다)."""

    def __init__(self, repo: CloudRepository, parent=None):
        super().__init__(parent)
        self.repo = repo
        self.busy = False
        self.setWindowTitle("팀 암호 바꾸기")
        self.resize(px(480), px(380))
        hint = QLabel("새 총관리자 팀 암호를 정해요. <b>지금 암호를 몰라도 돼요.</b><br>"
                      "등록한 계정과 비밀번호, 근무자가 쓰는 열쇠는 그대로예요.<br><br>"
                      "• 이 PC에서는 새 암호를 다시 입력하지 않아도 돼요.<br>"
                      "• 총관리자로 쓰는 <b>다른 PC</b>에서는 AM을 다시 켤 때 새 암호를 한 번 입력해야 해요.<br>"
                      "• 새 암호도 <b>나중에 다시 볼 수 없어요.</b> 먼저 안전한 곳에 적어 두세요.")
        hint.setTextFormat(Qt.RichText)
        hint.setWordWrap(True)
        hint.setObjectName("hintBox")
        self.p1, self.p2 = QLineEdit(), QLineEdit()
        for e in (self.p1, self.p2):
            e.setEchoMode(QLineEdit.Password)
            e.textChanged.connect(self._check)
        self.p1.setPlaceholderText("8자 이상")
        self.show_pw = QCheckBox("입력한 암호 보기")
        self.show_pw.toggled.connect(lambda on: [e.setEchoMode(QLineEdit.Normal if on else QLineEdit.Password)
                                                 for e in (self.p1, self.p2)])
        self.noted = QCheckBox("새 암호를 안전한 곳에 적어 뒀어요")
        self.noted.toggled.connect(self._check)
        form = QFormLayout()
        form.addRow("새 팀 암호", self.p1)
        form.addRow("한 번 더", self.p2)
        form.addRow("", self.show_pw)
        form.addRow("", self.noted)
        self.state = muted("")
        self.state.setWordWrap(True)
        self.ok_btn = button("바꾸기", "primary", self._start)
        self.cancel_btn = button("취소", "", self.reject)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.ok_btn)
        row.addWidget(self.cancel_btn)
        lay = QVBoxLayout(self)
        lay.addWidget(hint)
        lay.addLayout(form)
        lay.addWidget(self.state)
        lay.addStretch(1)
        lay.addLayout(row)
        self._check()

    def _check(self, *_):
        a, b = self.p1.text(), self.p2.text()
        why = ""
        if a and len(a) < 8:
            why = "8자 이상으로 정하세요."
        elif a and a != a.strip():
            why = "암호 앞뒤에 빈칸이 있어요. 빈칸을 지우세요."
        elif b and a != b:
            why = "두 칸의 암호가 달라요."
        elif a and a == b and not self.noted.isChecked():
            why = "암호를 적어 두고 위 칸을 체크하세요."
        self.state.setText(why)
        self.ok_btn.setEnabled(not self.busy and bool(a) and a == b and not why)

    def _lock(self, on: bool) -> None:
        self.busy = on
        for w in (self.p1, self.p2, self.noted, self.cancel_btn):
            w.setEnabled(not on)
        self._check()
        if on:
            self.state.setText("바꾸는 중이에요. 끝날 때까지 AM을 끄지 마세요…")

    def _start(self) -> None:
        if self.busy or not self.ok_btn.isEnabled():
            return
        repo, new = self.repo, self.p1.text()
        self._lock(True)
        # 다른 서버 일과 겹치지 않게 같은 작업 줄에서 (열쇠를 다시 읽는 일과 섞이지 않음)
        bg().run(repo, lambda: repo.change_team_key(new, lambda key: save_new_team_key(repo.url, key)),
                 self._done, self._fail)

    def _done(self, key: bytes) -> None:
        saved = confirm_new_team_key(self.repo.url, key)
        self._lock(False)
        QMessageBox.information(self, "팀 암호", "팀 암호를 바꿨어요.\n\n총관리자로 쓰는 다른 PC에서는 AM을 다시 켜고 "
                                "새 암호를 입력하세요."
                                + ("" if saved else "\n\n이 PC에서도 AM을 다시 켤 때 새 암호를 물을 수 있어요."))
        self.accept()

    def _fail(self, e) -> None:
        self._lock(False)
        if isinstance(e, KeyChangeUnclear):
            # 바뀌었을 수도 있다: 지금 열쇠와 새 열쇠가 모두 이 PC에 있으니, 다시 켜면 맞는 쪽으로 열린다
            QMessageBox.warning(self, "팀 암호", f"{e}\n\n지금 쓰던 열쇠와 새 열쇠를 모두 이 PC에 저장해 뒀어요.\n"
                                "• 새로 정한 암호를 적은 메모를 버리지 마세요.\n"
                                "• 인터넷 연결을 확인하고 AM을 완전히 껐다가 다시 켜세요. 맞는 열쇠로 열려요.\n"
                                "• 다시 켜기 전에는 팀 암호를 또 바꾸거나 새 팀을 만들지 마세요.")
            self.reject()
            return
        # 서버가 거절했거나 보내기 전에 멈춤 → 바뀌지 않음. (저장해 둔 새 열쇠는 남아 있어도 서버와 안 맞아 쓰이지 않는다)
        QMessageBox.warning(self, "팀 암호를 바꾸지 못했어요", str(e) if isinstance(e, RepoError) else f"오류: {e}")

    def reject(self) -> None:
        if not self.busy:   # 바꾸는 중에는 Esc나 X로 닫히지 않게
            super().reject()

    def closeEvent(self, e) -> None:
        if self.busy:
            e.ignore()
        else:
            super().closeEvent(e)


def _personal_key(repo: CloudRepository) -> None:
    """관리자/근무자(가입 대기 포함): 개인 열쇠를 준비하고 이 PC에 잠가서 저장한다."""
    s = settings()
    store_key = f"user_key/{repo.url}/{repo.user_id}"
    stored = s.value(store_key, "")
    priv = repo.open_personal_key(unprotect_key(stored) if stored else None)
    s.setValue(store_key, protect_key(priv))


def _unlock(repo: CloudRepository) -> bool:
    if repo.me.is_super:
        if not _unlock_super(repo):
            return False
    else:
        _personal_key(repo)
        if not repo.teams:
            QMessageBox.information(None, "팀 배정 대기",
                                    "아직 팀에 배정되지 않았어요.\n총관리자나 관리자가 팀을 정해 주면 사용할 수 있어요.")
            return False
    try:
        repo.grant_missing_keys()  # 내가 관리하는 팀에 새로 들어온 사람에게 팀 열쇠 넘겨주기
    except RepoError:
        pass
    if not repo.usable_teams():
        return KeyWaitDialog(repo).exec() == QDialog.Accepted
    return True


class KeyWaitDialog(QDialog):
    """팀 열쇠를 받을 때까지 기다린다. 총관리자나 팀 관리자 프로그램이 켜져 있으면 몇 초 안에 넘어온다."""

    CHECK_MS = 4000

    def __init__(self, repo: CloudRepository, parent=None):
        super().__init__(parent)
        self.repo = repo
        self.setWindowTitle("팀 열쇠 받는 중")
        self.resize(px(420), px(170))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(20), px(16), px(20), px(16))
        msg = QLabel("팀 열쇠를 기다리고 있어요. 받으면 바로 열려요.\n"
                     "총관리자나 팀 관리자의 프로그램이 켜져 있으면 몇 초 안에 넘어와요.")
        msg.setWordWrap(True)
        lay.addWidget(msg)
        bar = QProgressBar()
        bar.setRange(0, 0)  # 계속 움직이는 막대
        bar.setTextVisible(False)
        bar.setFixedHeight(px(6))
        lay.addWidget(bar)
        self.state = muted("")
        lay.addWidget(self.state)
        lay.addStretch(1)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(button("닫기", "", self.reject))
        lay.addLayout(row)
        self.tries = 0
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._check)
        self.timer.start(self.CHECK_MS)

    def _check(self) -> None:
        self.tries += 1
        try:
            self.repo.reopen_keys()
        except RepoError as e:
            self.state.setText(f"서버 확인 중: {e}")
            return
        if self.repo.usable_teams():
            self.timer.stop()
            self.accept()
            return
        if self.tries >= 8:
            self.state.setText("아직이에요. 총관리자에게 프로그램을 켜 달라고 하세요.")

    def reject(self) -> None:
        self.timer.stop()
        super().reject()


def cloud_target() -> tuple[str, str] | None:
    """접속할 (주소, anon 키). 배포용 exe에 들어 있는 값이 있으면 그것을 쓰고, 없으면 연결 설정 값.
    클라우드를 쓰지 않으면 None."""
    fixed = built_in()
    if fixed:
        return fixed
    s = settings()
    if s.value("mode") == "cloud":
        return s.value("url", ""), s.value("anon_key", "")
    return None


def start_repository():
    """연결 방식에 맞는 저장소를 준비한다. 사용자가 취소하면 None."""
    s = settings()
    if not built_in() and not s.value("mode", ""):
        if not ConnectionDialog().exec():
            return None
    message = ""
    try_auto = True
    while True:
        target = cloud_target()
        if target is None:
            return Repository()
        repo = CloudRepository(*target)
        repo.on_session = lambda token, url=repo.url: save_auto_login(url, token)
        if try_auto and s.value("skip_auto_once", False, type=bool):
            s.setValue("skip_auto_once", False)
            try_auto = False
        token = stored_token(repo.url) if try_auto else None
        try_auto = False
        logged_in = False
        if token:
            auto = AutoLoginDialog(repo, token)
            if auto.exec():
                logged_in = True
            elif auto.error:
                clear_auto_login(repo.url)
                s.setValue("auto_login", True)  # 다시 로그인하면 또 저장되게
                message = auto.error
        if not logged_in:
            result = LoginDialog(repo, message=message).exec()
            message = ""
            if result == 2:
                continue
            if not result:
                return None
        try:
            if repo.me.role == "pending":
                _personal_key(repo)  # 승인되면 바로 팀 열쇠를 받을 수 있게 미리 올려 둔다
                QMessageBox.information(None, "승인 대기",
                                        f"{repo.me.display_name}님, 가입 요청이 접수됐어요.\n관리자가 승인하면 사용할 수 있어요.")
                return None
            if not _unlock(repo):
                return None
        except NeedPassword as e:
            message = str(e)
            continue
        except RepoError as e:
            QMessageBox.warning(None, "오류", str(e))
            return None
        return repo
