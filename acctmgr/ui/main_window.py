from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QFileDialog, QFrame, QHBoxLayout, QHeaderView, QInputDialog, QLabel,
    QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox, QStackedWidget, QTableWidget,
    QTableWidgetItem, QToolButton, QVBoxLayout, QWidget,
)

from .. import logsetup
from ..db import Repository, RepoError
from ..importer import import_workbook, snapshot
from ..models import GAMES, ROLES, set_games
from ..version import __version__
from .accounts import AccountsTab
from .agents import AgentsTab
from .bg import bg
from .common import (
    ToggleSwitch, ZOOM_STEP, apply_appearance, button, label, muted, page_header, px, scale, style_table, theme,
    zoom_rows,
)
from ..defaults import built_in
from .connect import ConnectionDialog, clear_auto_login, settings
from .update_ui import manual_check
from .schedule_tab import ScheduleTab
from .teams import TeamsTab
from .workers import WorkersTab
from .sheet import SheetNav, rebuild_columns
from .workplace import WorkplaceTab

POLL_MS = 8000


class HistoryTab(QWidget):
    def __init__(self, repo):
        super().__init__()
        self.setObjectName("page")
        self.repo = repo
        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 24, 28, 20)
        lay.setSpacing(16)
        lay.addWidget(page_header("변경 기록", "누가 언제 무엇을 바꿨는지 최근 500건을 보여줘요"))
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["시각", "작업자", "작업", "내용"])
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)

        style_table(self.table)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(px(34))
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignCenter)
        self.nav = SheetNav(self.table, "zoom_history", self.restyle)   # Ctrl+휠 = 표 크기, 휠 누르고 끌기 = 이동
        lay.addWidget(self.table, 1)
        lay.addWidget(muted("표 크기: Ctrl+휠로 조절, 휠 버튼을 누른 채 끌면 이동"))

    def restyle(self) -> None:
        self.table.verticalHeader().setDefaultSectionSize(zoom_rows(getattr(self, "nav", None), 36))
        self.table.resizeColumnsToContents()

    def refresh(self) -> None:
        self.show_data(self.fetch())

    def fetch(self):
        """서버에서 읽기만 (뒤 작업 줄에서 불러도 됨)."""
        return self.repo.list_log()

    def show_data(self, rows) -> None:
        self.table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, key in enumerate(("at", "actor", "action", "detail")):
                self.table.setItem(r, c, QTableWidgetItem(str(row[key])))
        self.table.resizeColumnsToContents()
        self.table.setColumnWidth(0, max(self.table.columnWidth(0), 160))


class MainWindow(QMainWindow):
    def __init__(self, repo, banner: str = ""):
        super().__init__()
        self.repo = repo
        self._loading: set = set()     # 뒤에서 다시 읽는 중인 메뉴
        self._again: set = set()       # 읽는 중에 다시 읽어 달라고 한 메뉴
        self._polling = False
        self.banner_text = banner          # 근무자 시점 보기 창이면 위에 띠를 보여줌
        self._view_windows = []
        self.cloud = repo.is_cloud
        me = repo.me
        if not self.cloud:
            repo.actor = settings().value("actor", "") or self._ask_actor(first=True)
        self._update_title()
        # 기본 창 크기 1280×720 (화면이 더 작으면 화면 안에 들어가게)
        scr = QApplication.primaryScreen()
        avail = scr.availableGeometry() if scr else None
        self.resize(min(1280, avail.width()) if avail else 1280, min(720, avail.height()) if avail else 720)

        # 게임 종류 불러오기 (계정 표의 게임별 열이 여기에 맞춰 만들어짐)
        self._load_games()

        # 페이지
        self.work = WorkplaceTab(repo)
        self.accounts = AccountsTab(repo)
        self.history = HistoryTab(repo)
        self.schedule = ScheduleTab(repo)   # 시간표: 팀 사람 모두 보기, 바꾸기는 관리자
        self.workers_tab = WorkersTab(repo) if (self.cloud and me.is_admin) else None
        self.teams_tab = TeamsTab(repo) if (self.cloud and me.is_super) else None
        # PC 조종: LD CLOUD 실행기에 명령 보내기 (관리자, 또는 'PC 조종' 권한을 받은 사람)
        self.agents_tab = AgentsTab(repo) if (self.cloud and (me.is_admin or me.can("can_control_pc")
                                                             or me.can("can_link_agent"))) else None
        # 근무자는 근무자 관리에서 켜 준 메뉴만 보인다 (관리자는 전부)
        self.pages = []
        if me.can("can_view_workplace"):
            self.pages.append(("작업장", self.work))
        if me.can("can_view_accounts"):
            self.pages.append(("계정", self.accounts))
        if self.agents_tab:
            self.pages.append(("PC 조종", self.agents_tab))
        self.pages.append(("시간표", self.schedule))
        self.pages.append(("변경 기록", self.history))
        if self.workers_tab:
            self.pages.append(("근무자 관리", self.workers_tab))
            self.workers_tab.changed.connect(self._after_change)
        if self.teams_tab:
            self.pages.append(("팀 관리", self.teams_tab))
            self.teams_tab.changed.connect(self._fill_team_box)
        self.stack = QStackedWidget()
        for _, w in self.pages:
            self.stack.addWidget(w)
        self.work.changed.connect(self._after_change)
        self.accounts.changed.connect(self._after_change)
        self.schedule.changed.connect(self._after_change)
        self.accounts.games_changed_signal.connect(self._games_changed)

        central = QWidget()
        h = QHBoxLayout(central)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        h.addWidget(self._sidebar())
        if self.banner_text:
            right = QVBoxLayout()
            right.setContentsMargins(0, 0, 0, 0)
            right.setSpacing(0)
            band = QLabel(self.banner_text)
            band.setWordWrap(True)
            band.setStyleSheet("background:#B45309; color:white; padding:8px 16px; font-weight:bold;")
            right.addWidget(band)
            right.addWidget(self.stack, 1)
            h.addLayout(right, 1)
        else:
            h.addWidget(self.stack, 1)
        self.setCentralWidget(central)

        self._last_change = None
        self.refresh_all(wait=True)
        if self.cloud:
            self.timer = QTimer(self)
            self.timer.timeout.connect(self._poll)
            self.timer.start(POLL_MS)
        if me.is_super and repo.is_empty():
            QMessageBox.information(self, "시작하기", "아직 데이터가 없어요.\n왼쪽 아래 메뉴에서 엑셀을 가져오거나 로컬 데이터를 올리세요.")

    # ---------------------------------------------------------------- 사이드바
    def _sidebar(self) -> QFrame:
        side = self.side = QFrame()
        side.setObjectName("sidebar")
        side.setFixedWidth(px(220))
        lay = QVBoxLayout(side)
        lay.setContentsMargins(14, 20, 14, 14)
        lay.setSpacing(6)
        lay.addWidget(label("AM", "appTitle"))
        lay.addWidget(label(f"v{__version__} · {'클라우드' if self.cloud else '이 PC에 저장'}", "appVersion"))
        lay.addSpacing(10)
        self.team_box = QComboBox()
        self.team_box.setToolTip("팀마다 컴퓨터, 계정, 게임 종류가 따로예요")
        self.team_box.currentIndexChanged.connect(self._team_chosen)
        if self.cloud:
            lay.addWidget(muted("팀"))
            lay.addWidget(self.team_box)
            self._fill_team_box()
        lay.addSpacing(10)

        self.nav = QListWidget()
        self.nav.setObjectName("nav")
        self.nav.setCursor(Qt.PointingHandCursor)
        for name, _ in self.pages:
            it = QListWidgetItem(name)
            it.setSizeHint(QSize(0, px(40)))
            self.nav.addItem(it)
        self.nav.setCurrentRow(0)
        self.nav.currentRowChanged.connect(self._go)
        lay.addWidget(self.nav, 1)

        # 보기 설정: 다크 모드 스위치, 화면 배율
        pref = QFrame()
        pref.setObjectName("prefBox")
        pl = QVBoxLayout(pref)
        pl.setContentsMargins(12, 10, 12, 10)
        pl.setSpacing(8)
        row = QHBoxLayout()
        row.addWidget(QLabel("다크 모드"))
        row.addStretch(1)
        self.dark = ToggleSwitch(theme() == "dark")
        self.dark.setToolTip("밝은 화면 / 어두운 화면 전환")
        self.dark.toggled.connect(lambda on: self.set_appearance(theme_name="dark" if on else "light"))
        row.addWidget(self.dark)
        pl.addLayout(row)
        pl.addWidget(QLabel("화면 배율 (전체)"))
        zr = QHBoxLayout()
        zr.setSpacing(4)
        zr.addWidget(button("-", "zoom", lambda: self.set_appearance(zoom=scale() - ZOOM_STEP), "화면 전체를 작게"))
        self.zoom_btn = button(f"{round(scale() * 100)}%", "zoom", lambda: self.set_appearance(zoom=1.0), "누르면 100%로")
        zr.addWidget(self.zoom_btn, 1)
        zr.addWidget(button("+", "zoom", lambda: self.set_appearance(zoom=scale() + ZOOM_STEP), "화면 전체를 크게"))
        pl.addLayout(zr)
        lay.addWidget(pref)

        lay.addWidget(button("새로고침  (F5)", "", lambda: self.refresh_all()))
        act = QAction(self)
        act.setShortcut("F5")
        act.triggered.connect(lambda: self.refresh_all())
        self.addAction(act)

        user = QFrame()
        user.setObjectName("userBox")
        ul = QVBoxLayout(user)
        ul.setContentsMargins(12, 10, 12, 10)
        ul.setSpacing(2)
        ul.addWidget(label(self.repo.actor or "-", "title"))
        role = ROLES.get(self.repo.me.role, "") if self.cloud else "관리자"
        ul.addWidget(muted(role))
        more = QToolButton()
        more.setText("메뉴 열기")
        more.setCursor(Qt.PointingHandCursor)
        more.setPopupMode(QToolButton.InstantPopup)
        more.setMenu(self._menu())
        more.setToolButtonStyle(Qt.ToolButtonTextOnly)
        more.setMinimumWidth(px(170))
        ul.addSpacing(6)
        ul.addWidget(more)
        lay.addWidget(user)
        return side

    # ---------------------------------------------------------------- 보기 설정
    def set_appearance(self, theme_name: str | None = None, zoom: float | None = None) -> None:
        apply_appearance(theme_name, zoom)
        s = settings()
        s.setValue("theme", theme())
        s.setValue("zoom", scale())
        self.zoom_btn.setText(f"{round(scale() * 100)}%")
        self.side.setFixedWidth(px(220))
        for i in range(self.nav.count()):
            self.nav.item(i).setSizeHint(QSize(0, px(40)))
        self.dark.updateGeometry()
        self.dark.update()
        for _, t in self.pages:
            t.restyle()

    def _menu(self) -> QMenu:
        m = QMenu(self)
        me = self.repo.me
        if me.is_super:
            m.addAction("엑셀에서 가져오기... (지금 팀으로)", self._import)
        if self.cloud and me.is_super:
            m.addAction("이 PC의 로컬 데이터를 클라우드로 올리기...", self._upload_local)
        if not self.cloud:
            m.addAction("작업자 이름 바꾸기...", lambda: (self._ask_actor(), self._update_title()))
        if not built_in() and (not self.cloud or me.is_super):
            m.addAction("연결 설정... (다시 시작 필요)", self._connection)
        if self.cloud and me.is_super and not self.banner_text:
            m.addAction("근무자 시점으로 보기...", self._view_as)
        if self.cloud and not self.banner_text:
            m.addAction("다른 아이디로 로그인...", self._login_other)
            m.addAction("자동 로그인 끄기", self._auto_login_off)
        m.addSeparator()
        m.addAction(f"업데이트 확인... (지금 v{__version__})", self._check_update)
        m.addAction("오류 기록(로그) 폴더 열기", logsetup.open_log_folder)
        m.addSeparator()
        m.addAction("종료", self.close)
        return m

    def _go(self, row: int) -> None:
        if row < 0:
            return
        self.stack.setCurrentIndex(row)
        self._reload(self.stack.currentWidget())   # 받아 둔 내용을 바로 보여 주고, 새 내용은 뒤에서 읽어 바꿈

    # ---------------------------------------------------------------- 공통
    def _ask_actor(self, first: bool = False) -> str:
        name, ok = QInputDialog.getText(self, "작업자 이름", "변경 기록에 남길 이름을 입력하세요.",
                                        text="" if first else self.repo.actor)
        name = name.strip() if ok and name.strip() else (self.repo.actor or "관리자")
        settings().setValue("actor", name)
        self.repo.actor = name
        return name

    def _update_title(self) -> None:
        where = "클라우드" if self.cloud else "이 PC"
        role = ROLES.get(self.repo.me.role, "") if self.cloud else "관리자"
        team = self.repo.team() if self.cloud else None
        if team:
            where += f" · {team.name}"
        self.setWindowTitle(f"AM v{__version__} — {self.repo.actor} ({role}) · {where}")

    def _safe(self, fn) -> None:
        try:
            fn()
        except RepoError as e:
            logsetup.log.warning("새로고침 실패: %s", e)
            self.statusBar().showMessage(f"새로고침 실패: {e}", 10000)

    def _load_games(self) -> bool:
        """서버(또는 이 PC)의 게임 목록을 읽어 적용. 바뀌었으면 True."""
        try:
            games = self.repo.list_games()
        except RepoError:
            return False
        return self._set_games(games)

    def _set_games(self, games) -> bool:
        before = list(GAMES)
        set_games(games)
        rebuild_columns()
        return list(GAMES) != before

    def _games_changed(self) -> None:
        self.accounts.games_changed()
        self.work.games_changed()
        self._after_change()

    # ---------------------------------------------------------------- 팀
    def _fill_team_box(self) -> None:
        if not self.cloud:
            return
        self.team_box.blockSignals(True)
        self.team_box.clear()
        for t in self.repo.usable_teams():
            self.team_box.addItem(t.name, t.id)
        i = self.team_box.findData(self.repo.team_id)
        self.team_box.setCurrentIndex(max(i, 0))
        self.team_box.setEnabled(self.team_box.count() > 1)
        self.team_box.blockSignals(False)

    def _team_chosen(self, _i: int) -> None:
        tid = self.team_box.currentData()
        if tid is None or tid == self.repo.team_id:
            return
        try:
            self.repo.set_team(tid)
        except RepoError as e:
            QMessageBox.warning(self, "팀", str(e))
            return
        self._update_title()
        self._load_games()
        self._games_changed()
        self.refresh_all()

    def refresh_all(self, wait: bool = False) -> None:
        """전부 다시 읽기. 서버 읽기는 뒤 작업 줄에서 하고(화면이 멈추지 않게), 다 읽으면 그린다.
        wait=True(창을 처음 열 때)면 기다렸다가 모든 메뉴를 채운다."""
        pages = [t for _, t in self.pages] if wait else [self.stack.currentWidget()]
        pages = [t for t in pages if t is not None]
        before = self.repo.team_id if self.cloud else None

        def fetch():
            if self.cloud:
                try:
                    self.repo.reopen_keys()   # 팀이 추가/삭제되거나 열쇠를 새로 받았을 수 있음
                    self.repo.grant_missing_keys()
                except RepoError as e:
                    logsetup.log.warning("팀 열쇠 확인 실패: %s", e)
            try:
                games = self.repo.list_games()
            except RepoError:
                games = None
            return games, [(t, t.fetch()) for t in pages], self.repo.last_change()

        def done(res) -> None:
            games, datas, last = res
            if self.cloud:
                self._fill_team_box()
                if self.repo.team_id is None and self.repo.usable_teams() == [] and hasattr(self.repo, "ciphers"):
                    QMessageBox.information(self, "팀", "볼 수 있는 팀이 없어요. 프로그램을 다시 시작하세요.")
                    QApplication.quit()
                    return
                if self.repo.team_id != before:
                    self._update_title()
            if games is not None and self._set_games(games):  # 다른 PC에서 관리자가 게임을 추가한 경우
                self.accounts._build_filters()
            for t, data in datas:
                t.show_data(data)
            self._last_change = last

        def fail(e) -> None:
            if not isinstance(e, RepoError):
                raise e
            logsetup.log.warning("새로고침 실패: %s", e)
            self.statusBar().showMessage(f"새로고침 실패: {e}", 10000)

        if wait:
            try:
                res = fetch()
            except RepoError as e:
                fail(e)
                return
            done(res)
        else:
            bg().run(self.repo, fetch, done, fail)

    def _reload(self, page) -> None:
        """그 메뉴만 뒤에서 다시 읽고, 다 읽으면 그린다 (이미 읽는 중이면 또 안 읽음)."""
        if page is None:
            return
        if page in self._loading:
            self._again.add(page)   # 읽는 중이면 끝나자마자 한 번 더
            return
        self._loading.add(page)

        def done(data) -> None:
            self._loading.discard(page)
            if page in self._again:
                self._again.discard(page)
                self._reload(page)
                return
            page.show_data(data)

        def fail(e) -> None:
            self._loading.discard(page)
            if page in self._again:
                self._again.discard(page)
                self._reload(page)
                return
            logsetup.log.warning("새로고침 실패: %s", e)
            self.statusBar().showMessage(f"새로고침 실패: {e}", 10000)
        bg().run(self.repo, page.fetch, done, fail)

    def closeEvent(self, e) -> None:
        # 방금 누른 저장이 아직 서버로 가는 중이면 끝날 때까지 잠깐 기다렸다가 닫는다 (저장이 사라지지 않게)
        if bg().pending:
            self.statusBar().showMessage("저장 마무리하는 중…")
            bg().wait(15)
        super().closeEvent(e)

    def _after_change(self) -> None:
        """내가 무언가 바꾼 뒤: 다른 메뉴는 열 때 다시 읽으므로 여기선 '마지막 변경 번호'만 (뒤에서)."""
        def done(n) -> None:
            self._last_change = n
        bg().run(self.repo, self.repo.last_change, done, lambda e: logsetup.log.warning("변경 번호 확인 실패: %s", e))

    def _poll(self) -> None:
        """몇 초마다: 팀 열쇠 넘겨주기, 실행기에 자리 계정 올리기, 다른 사람이 바꿨는지 확인 — 모두 뒤에서."""
        if self._polling:
            return
        self._polling = True
        admin, agents = self.repo.me.is_admin, bool(self.agents_tab)

        def fetch():
            given = 0
            if admin:
                # 팀 열쇠를 기다리는 사람이 있으면 넘겨준다 (근무자가 로그인한 뒤 몇 초 안에 받게)
                try:
                    given = self.repo.grant_missing_keys()
                except RepoError as e:
                    logsetup.log.warning("팀 열쇠 넘겨주기 실패: %s", e)
            if agents:
                # 작업장 자리 계정이 바뀌었으면 그 PC 실행기에 새 계정을 잠가서 올려 둔다 (A/B 로그인용)
                try:
                    self.repo.sync_pc_creds()
                except RepoError as e:
                    logsetup.log.warning("PC 계정 올리기 실패: %s", e)
            return given, self.repo.last_change()

        def done(res) -> None:
            self._polling = False
            given, n = res
            if given:
                self.statusBar().showMessage(f"{given}명에게 팀 열쇠를 넘겨줬어요.", 8000)
            if QApplication.activeModalWidget() or bg().pending:
                return  # 수정 창이 열려 있거나 내 저장이 아직 진행 중이면 다음 차례에
            if n != self._last_change:
                self.refresh_all()
                self.statusBar().showMessage("다른 사람이 바꾼 내용을 반영했어요.", 5000)

        def fail(e) -> None:
            self._polling = False
            self.statusBar().showMessage(f"서버 연결 확인 중: {e}", 10000)
        bg().run(self.repo, fetch, done, fail)

    def _check_update(self) -> None:
        if manual_check(self):
            QApplication.quit()

    def _view_as(self) -> None:
        """총관리자: 고른 사람의 역할·팀·권한으로 보이는 화면을 따로 연다 (보기 전용)."""
        from .viewas import ViewAsRepo
        try:
            people = [p for p in self.repo.list_workers() if p.role in ("admin", "worker")]
        except RepoError as e:
            QMessageBox.warning(self, "근무자 시점", str(e))
            return
        if not people:
            QMessageBox.information(self, "근무자 시점", "볼 수 있는 근무자나 관리자가 없어요.")
            return
        names = {t.id: t.name for t in self.repo.teams}
        items = [f"{p.display_name} ({ROLES.get(p.role, p.role)} · {', '.join(names.get(t, '?') for t in p.teams) or '팀 없음'})"
                 for p in people]
        choice, ok = QInputDialog.getItem(self, "근무자 시점으로 보기", "누구의 화면으로 볼까요?", items, 0, False)
        if not ok:
            return
        who = people[items.index(choice)]
        if not who.teams:
            QMessageBox.information(self, "근무자 시점", "이 사람은 아직 팀이 없어서 볼 화면이 없어요.")
            return
        view = ViewAsRepo(self.repo, who)
        w = MainWindow(view, banner=f"{who.display_name}({ROLES.get(who.role, who.role)}) 시점으로 보는 중 — 보기만 할 수 있어요. "
                                    "데이터는 총관리자 로그인으로 읽어서 실제와 아주 조금 다를 수 있어요. 창을 닫으면 끝나요.")
        w.setWindowTitle(f"[{who.display_name} 시점] AM v{__version__}")
        w.resize(self.size())
        w.show()
        self._view_windows.append(w)

    def _login_other(self) -> None:
        """다른 아이디(예: 근무자 아이디)로 로그인: 프로그램을 다시 켜고 이번 한 번은 자동 로그인 없이 로그인 창을 띄운다."""
        if QMessageBox.question(self, "다른 아이디로 로그인",
                                "프로그램을 다시 켜고 로그인 창을 띄울까요?\n"
                                "(이번 한 번만 자동 로그인을 건너뛰어요. 그 아이디의 비밀번호가 필요해요)") != QMessageBox.Yes:
            return
        import sys
        from PySide6.QtCore import QProcess
        settings().setValue("skip_auto_once", True)
        args = [] if getattr(sys, "frozen", False) else sys.argv
        from ..selfname import current_exe
        if QProcess.startDetached(str(current_exe()) if getattr(sys, "frozen", False) else sys.executable, args):
            QApplication.quit()
        else:
            QMessageBox.warning(self, "다른 아이디로 로그인", "다시 켜지 못했어요. 프로그램을 직접 껐다 켜 주세요.")

    def _auto_login_off(self) -> None:
        clear_auto_login(self.repo.url)
        QMessageBox.information(self, "자동 로그인", "자동 로그인을 껐어요. 다음에 켤 때는 비밀번호를 입력해야 해요.")

    def _connection(self) -> None:
        if ConnectionDialog(self).exec():
            QMessageBox.information(self, "연결 설정", "저장했어요. 프로그램을 다시 시작하면 적용돼요.")

    # ---------------------------------------------------------------- 데이터 넣기
    def _confirm_replace(self) -> bool:
        if self.repo.is_empty():
            return True
        where = "클라우드" if self.cloud else "프로그램"
        return QMessageBox.question(
            self, "데이터 바꾸기",
            f"지금 {where}{self._team_label()}에 있는 계정, 컴퓨터, 배정 정보를 모두 지우고 새 내용으로 바꿀까요?\n(변경 기록은 남아요)"
        ) == QMessageBox.Yes

    def _team_label(self) -> str:
        t = self.repo.team() if self.cloud else None
        return f"의 '{t.name}' 팀" if t else ""

    def _import(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "엑셀 파일 선택", "", "Excel (*.xlsx)")
        if not path or not self._confirm_replace():
            return
        try:
            report = import_workbook(path, self.repo)
        except Exception as e:  # 엑셀 형식 문제는 그대로 보여준다
            logsetup.log.exception("엑셀 가져오기 실패")
            QMessageBox.critical(self, "가져오기 실패", str(e))
            return
        self.refresh_all()
        QMessageBox.information(self, "가져오기 완료", report.text())

    def _upload_local(self) -> None:
        local = Repository()
        if local.is_empty():
            QMessageBox.information(self, "로컬 데이터 올리기", "이 PC에 저장된 로컬 데이터가 없어요.")
            return
        accounts, pcs, links = snapshot(local)
        if QMessageBox.question(
                self, "로컬 데이터 올리기",
                f"이 PC의 데이터(계정 {len(accounts)}개, 컴퓨터 {len(pcs)}대, 배정 {len(links)}건)를 클라우드로 올릴까요?\n"
                "담당자는 모두 '지정 안 함'으로 올라가요.") != QMessageBox.Yes:
            return
        if not self._confirm_replace():
            return
        try:
            n = self.repo.bulk_import(accounts, pcs, links)
        except RepoError as e:
            QMessageBox.warning(self, "올리기 실패", str(e))
            return
        self.refresh_all()
        QMessageBox.information(self, "올리기 완료", f"계정 {len(accounts)}개, 컴퓨터 {len(pcs)}대, 배정 {n}건을 올렸어요.")
