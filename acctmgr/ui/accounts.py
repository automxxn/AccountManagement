"""계정 화면: 전체 계정 표, 상태별 필터, 추가/수정/삭제."""
from __future__ import annotations

import copy
import time
from collections import Counter

from PySide6.QtCore import QEvent, Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemDelegate, QAbstractItemView, QApplication, QButtonGroup, QDialog, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QFrame, QMessageBox, QPushButton,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from ..db import Repository, RepoError
from ..models import (
    DEFAULT_GAMES, GAMES, Location, set_games, STATUS_AUTH, STATUS_AVAILABLE, STATUS_BANNED, STATUS_IN_USE, STATUS_WITHDRAWN, Account, norm_login,
)
from .bg import bg, reload_async
from .common import (
    WARN, FlowLayout, GridDelegate, T, button, confirm_banned_game, copy_text, game_colors, group, muted, page_header, px,
    run_safely, status_color, style_table,
)
from .dialogs import AccountDialog, CharacterDialog
from .sheet import (
    ACC_CHAR, ACC_FLAG, ACCOUNT_COLUMNS, ID_ROLE, USE_COL, CharClicks, flag_apply, flag_menu, SheetNav, cap_widths, fill_account_cells, inline_apply,
    inline_target, inline_value, is_editing, rebuild_columns, usage_menu,
)

COLUMNS = ACCOUNT_COLUMNS
CHAR_COLS = ACC_CHAR     # 캐릭터 칸: 한 번 = 고르기, 두 번 = 바로 고치기, 세 번 = 캐릭터 창

class InlineDelegate(GridDelegate):
    """칸 바로 고치기. 고치는 칸을 곧바로 한 번 더 누르면(=두 번 클릭) 고치기를 그만두고 창을 연다.
    캐릭터 칸은 CharClicks가 따로 처리한다 (세 번 = 창)."""

    def __init__(self, tab):
        super().__init__(tab.table)
        self.tab = tab
        self._opened = 0.0
        self._index = (0, 0)

    def createEditor(self, parent, option, index):
        ed = QLineEdit(parent)
        ed.setFrame(False)
        self._opened = time.monotonic()
        self._index = (index.row(), index.column())
        ed.installEventFilter(self)
        return ed

    def setEditorData(self, editor, index) -> None:
        editor.setText(self.tab._raw_value(index.row(), index.column()))
        editor.selectAll()

    def setModelData(self, editor, model, index) -> None:
        self.tab._commit_cell(index.row(), index.column(), editor.text())

    def eventFilter(self, obj, ev) -> bool:
        if isinstance(obj, QLineEdit) and self._index[1] in CHAR_COLS:
            return self.tab.clicks.editor_press(self, obj, ev) or super().eventFilter(obj, ev)
        if isinstance(obj, QLineEdit) and ev.type() in (QEvent.MouseButtonPress, QEvent.MouseButtonDblClick)                 and time.monotonic() - self._opened < QApplication.doubleClickInterval() / 1000:
            r, c = self._index
            self.closeEditor.emit(obj, QAbstractItemDelegate.RevertModelCache)   # 저장하지 않고 닫기
            QTimer.singleShot(0, lambda: self.tab._open_dialog(r, c))
            return True
        return super().eventFilter(obj, ev)


BAN_USE_FILTER = "정지 게임 용도"   # 정지된 게임을 용도로 쓰고 있는 계정 → 용도를 바꿔야 함


STATUS_FILTERS = ["전체", STATUS_AVAILABLE, STATUS_IN_USE, STATUS_BANNED, STATUS_AUTH, STATUS_WITHDRAWN]


def extra_filter_names() -> list[str]:
    """여러 개 같이 켤 수 있는 필터: 게임별 가능 + 게임별 정지 + 나머지 (켠 것을 모두 만족하는 계정만)"""
    return ([f"{g}가능" for g in GAMES] + [f"{g}정지" for g in GAMES]
            + [BAN_USE_FILTER, "OTP 있음", "지정PC", "중복 의심", "삭제 요청"])


def filter_names() -> list[str]:
    """필터 버튼 전부: 상태(하나만 고름) + 여러 개 켜는 필터 (게임 목록에 따라 바뀜)"""
    return STATUS_FILTERS + extra_filter_names()


class GamesDialog(QDialog):
    """게임 종류 관리: 추가하면 계정 표에 '○○닉', '○○ 레벨/직업', '○○정지' 열이 생긴다."""

    def __init__(self, games: list[str], parent=None):
        super().__init__(parent)
        self.setWindowTitle("게임 종류 관리")
        self.resize(px(500), px(600))
        self.games = list(games)
        self.list = QListWidget()
        self.list.setObjectName("pickList")
        # 끌어서 순서 바꾸기 (▲▼ 버튼으로도)
        self.list.setDragDropMode(QAbstractItemView.InternalMove)
        self.list.setDefaultDropAction(Qt.MoveAction)
        self.list.model().rowsMoved.connect(self._read_order)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(20), px(16), px(20), px(16))
        hint = QLabel("게임을 추가하면 계정 표에 닉, 레벨/직업, 정지 열이 생기고, 작업장의 초록불/빨간불도 늘어나요.\n"
                      "위에서부터의 순서가 계정 표 열, 필터, 작업장, PC 조종 메뉴 등 모든 화면의 순서가 돼요 "
                      "(팀 전체에 같이 적용). 줄을 끌거나 ▲▼로 옮기세요.\n"
                      "메랜과 플래닛은 지울 수 없어요(순서는 바꿀 수 있음). 지운 게임의 캐릭터와 정지 정보는 지워지지 않고 숨겨지기만 해요.")
        hint.setWordWrap(True)
        hint.setObjectName("help")
        lay.addWidget(hint)
        mid = QHBoxLayout()
        mid.addWidget(self.list, 1)
        side = QVBoxLayout()
        side.addWidget(button("▲ 위로", "", lambda: self._move(-1)))
        side.addWidget(button("▼ 아래로", "", lambda: self._move(1)))
        side.addStretch(1)
        mid.addLayout(side)
        lay.addLayout(mid, 1)
        row = QHBoxLayout()
        row.addWidget(button("+ 게임 추가", "", self._add))
        row.addWidget(button("선택한 게임 빼기", "danger", self._remove))
        row.addStretch(1)
        row.addWidget(button("저장", "primary", self.accept))
        row.addWidget(button("취소", "", self.reject))
        lay.addLayout(row)
        self._fill()

    def _fill(self, select: int = -1) -> None:
        self.list.clear()
        for i, g in enumerate(self.games):
            it = QListWidgetItem(f"{i + 1}.  {g}" + ("  (기본)" if g in DEFAULT_GAMES else ""))
            it.setData(Qt.UserRole, g)
            it.setForeground(QColor(game_colors(g)[0]))   # 글씨를 그 게임 색으로
            self.list.addItem(it)
        if 0 <= select < self.list.count():
            self.list.setCurrentRow(select)

    def _read_order(self, *_):
        """끌어서 옮긴 뒤: 목록의 순서를 읽어 번호를 다시 매김."""
        self.games = [self.list.item(i).data(Qt.UserRole) for i in range(self.list.count())]
        cur = self.list.currentRow()
        QTimer.singleShot(0, lambda: self._fill(cur))

    def accept(self) -> None:
        # 저장할 때는 지금 화면에 보이는 순서를 그대로 쓴다 (끌어 옮긴 직후라도)
        self.games = [self.list.item(i).data(Qt.UserRole) for i in range(self.list.count())]
        super().accept()

    def _move(self, d: int) -> None:
        r = self.list.currentRow()
        if r < 0 or not 0 <= r + d < len(self.games):
            return
        self.games[r], self.games[r + d] = self.games[r + d], self.games[r]
        self._fill(r + d)

    def _add(self) -> None:
        name, ok = QInputDialog.getText(self, "게임 추가", "게임 이름 (예: 아르테일)")
        name = name.strip()
        if not ok or not name:
            return
        if name in self.games:
            QMessageBox.information(self, "게임 추가", "이미 있는 게임이에요.")
            return
        self.games.append(name)
        self._fill()

    def _remove(self) -> None:
        r = self.list.currentRow()
        if r < 0:
            return
        g = self.games[r]
        if g in DEFAULT_GAMES:
            QMessageBox.information(self, "게임 빼기", "메랜과 플래닛은 뺄 수 없어요.")
            return
        if QMessageBox.question(self, "게임 빼기",
                                f"'{g}' 열을 계정 표에서 뺄까요?\n캐릭터와 정지 정보는 지워지지 않고, 다시 추가하면 보여요.") \
                == QMessageBox.Yes:
            self.games.pop(r)
            self._fill()


class AccountsTab(QWidget):
    changed = Signal()
    games_changed_signal = Signal()

    def __init__(self, repo: Repository):
        super().__init__()
        self.setObjectName("page")
        self.repo = repo
        self.accs: list[Account] = []
        self.show_pw = False
        self._edit_seq = 0     # 내가 고칠 때마다 +1 (뒤에서 읽어 온 예전 결과를 버리려고)
        self._busy_ops = 0     # 서버에 보내 놓고 답을 기다리는 내 고치기 수
        me = repo.me

        right = []
        if me.is_admin:
            right.append(button("게임 종류 관리", "", self._manage_games, "게임을 추가하면 닉/레벨직업/정지 열이 생겨요"))
        if me.can("can_add_account"):
            right.append(button("+ 계정 추가", "primary", self._add))
        header = page_header("계정", "가지고 있는 모든 계정과 지금 어디에 들어 있는지 보여줘요", right)
        # 관리자: 근무자의 삭제 요청 알림
        self.req_banner = QLabel()
        self.req_banner.setObjectName("hintBox")
        self.req_banner.setTextFormat(Qt.RichText)
        self.req_banner.setCursor(Qt.PointingHandCursor)
        self.req_banner.setVisible(False)
        self.req_banner.mousePressEvent = lambda e: self._only_filter("삭제 요청")
        # 정지된 게임을 용도로 쓰고 있는 계정 알림 (용도를 바꿔야 함)
        self.ban_banner = QLabel()
        self.ban_banner.setObjectName("hintBox")
        self.ban_banner.setTextFormat(Qt.RichText)
        self.ban_banner.setCursor(Qt.PointingHandCursor)
        self.ban_banner.setVisible(False)
        self.ban_banner.mousePressEvent = lambda e: self._only_filter(BAN_USE_FILTER)

        self.filter_group = QButtonGroup(self)   # 상태 필터: 하나만
        self.filter_group.idClicked.connect(self._status_clicked)
        self.filter_btns: dict[str, QPushButton] = {}
        self.filters: list[str] = []
        self.filter_labels: dict[str, str] = {}
        self._counts: dict[str, int] = {}
        frow = QHBoxLayout()
        frow.setSpacing(px(12))
        # 필터: 상태 / 게임별(용도 색) / 기타로 줄을 나눔. 칸이 좁으면 줄 안에서 다음 줄로
        self.filter_box = QWidget()
        self.filter_lay = QVBoxLayout(self.filter_box)
        self.filter_lay.setContentsMargins(0, 0, 0, 0)
        self.filter_lay.setSpacing(px(6))
        frow.addWidget(self.filter_box, 1)
        self._build_filters()
        self.search = QLineEdit()
        self.search.setPlaceholderText("명의자, 아이디, 닉네임, 비고로 찾기")
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(px(220))
        self.search.textChanged.connect(self._render)
        frow.addWidget(self.search, 0, Qt.AlignTop)

        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)   # 바로 고치기는 한 번 누를 때 직접 연다

        style_table(self.table)
        delegate = InlineDelegate(self)
        delegate.closeEditor.connect(lambda *_: QTimer.singleShot(0, self._show_held))
        self.table.setItemDelegate(delegate)
        self._held = None      # 칸을 고치는 동안 도착한 새 내용 (다 고친 뒤에 보여 줌)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(px(36))
        self.table.horizontalHeader().setSortIndicator(-1, Qt.AscendingOrder)  # 처음엔 상태순(사용중 → 사용가능 → 정지 → 탈퇴)
        self.table.setSortingEnabled(True)
        self.table.setWordWrap(False)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.Interactive)
        hh.setStretchLastSection(True)
        hh.setDefaultAlignment(Qt.AlignCenter)  # 열 제목은 가운데
        self.table.cellClicked.connect(self._cell_clicked)
        self.table.cellDoubleClicked.connect(self._open_dialog)
        self.table.setMouseTracking(True)
        self.table.cellEntered.connect(
            lambda r, c: None if self.nav.drag else
            self.table.viewport().setCursor(Qt.IBeamCursor if self._can_inline(c) else Qt.ArrowCursor))
        self.nav = SheetNav(self.table, "table_zoom", self._render)  # Ctrl+휠 = 표 크기, 휠 누르고 끌기 = 이동
        self.clicks = CharClicks(self.table, self._char_key, self._pick_char, self._edit_char, self._open_dialog)

        # 아래 줄: 창이 좁으면 [표시 개수·표 크기] 덩어리와 버튼 덩어리가 두 줄로 나뉨 (잘리지 않게)
        brow = FlowLayout(spacing=px(10))
        self.count_label = muted()
        self.tzoom_btn = button("", "ghost", lambda: self.nav.set(1.0), "누르면 100%로")
        brow.addWidget(group(self.count_label, self.tzoom_btn, spacing=10))
        self.worker_names: dict = {}
        self.show_worker = False  # 담당 근무자 개념은 없앰 (근무자 관리의 보기 권한으로 대신)
        self.pw_btn = button("비번 보기")
        self.pw_btn.setCheckable(True)
        self.pw_btn.toggled.connect(self._toggle_pw)
        brow.addWidget(group(button("아이디 복사", "", lambda: self._copy("id")),
                             button("비번 복사", "", lambda: self._copy("pw")), self.pw_btn))
        edit = [button("수정" if me.can("can_edit_account") else "정보 보기", "", self._edit)]
        if me.can("can_delete_account"):
            edit.append(button("삭제" if me.is_admin else "삭제 요청", "danger", self._delete))
        if me.is_admin and repo.is_cloud:
            self.approve_btn = button("삭제 승인", "danger", self._approve, "근무자가 요청한 삭제를 확정해요 (되돌릴 수 없음)")
            self.reject_btn = button("삭제 거절", "", self._reject, "요청을 취소해서 근무자 화면에 다시 보이게 해요")
            edit += [self.approve_btn, self.reject_btn]
        brow.addWidget(group(*edit))

        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 24, 28, 20)
        lay.setSpacing(14)
        lay.addWidget(header)
        lay.addWidget(self.req_banner)
        lay.addWidget(self.ban_banner)
        lay.addLayout(frow)
        lay.addWidget(self.table, 1)
        lay.addLayout(brow)
        self.dups: set = set()
        self.nav.apply()

    def restyle(self) -> None:
        self.nav.apply()
        self._build_filters()      # 게임·상태 색이 테마를 따라가게
        self._apply_counts()

    def _filter_row(self, title: str) -> FlowLayout:
        row = QHBoxLayout()
        row.setSpacing(px(8))
        lab = QLabel(title)
        lab.setStyleSheet(f"color:{T('muted')}; font-weight:bold;")
        lab.setFixedWidth(px(34))
        lab.setContentsMargins(0, px(6), 0, 0)     # 칩 글자 높이에 맞춤
        row.addWidget(lab, 0, Qt.AlignTop)
        w = QWidget()
        flow = FlowLayout(w, spacing=px(6))
        row.addWidget(w, 1)
        holder = QWidget()
        holder.setLayout(row)
        row.setContentsMargins(0, 0, 0, 0)
        self.filter_lay.addWidget(holder)
        return flow

    @staticmethod
    def _chip_css(on_bg: str, on_fg: str, text: str = "") -> str:
        return ((f"QPushButton#chip {{ color:{text}; }}" if text else "")
                + f"QPushButton#chip:checked {{ background:{on_bg}; border-color:{on_bg}; color:{on_fg}; }}")

    def _build_filters(self) -> None:
        """필터 버튼을 (다시) 만든다. 게임이 추가되면 '○○가능'·'○○정지' 버튼이 생긴다.
        상태(전체·사용가능·…)는 하나만, 나머지는 여러 개를 같이 켤 수 있다 (켠 것을 모두 만족하는 계정만)."""
        current = self._status_filter() if self.filters else "전체"
        extras = self._extra_filters() if self.filters else set()
        for b in list(self.filter_btns.values()):
            if self.filter_group.id(b) >= 0:
                self.filter_group.removeButton(b)
            b.setParent(None)
            b.deleteLater()
        self.filter_btns.clear()
        while self.filter_lay.count():
            it = self.filter_lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        self.filters = filter_names()
        self.filter_labels = {}
        surface = T("surface")

        def make(name: str, label: str, css: str = "") -> QPushButton:
            i = self.filters.index(name)
            b = button(label, "chip")
            b.setCheckable(True)
            if css:
                b.setStyleSheet(css)
            if name in STATUS_FILTERS:
                self.filter_group.addButton(b, i)
            else:
                b.setToolTip("여러 개를 같이 켤 수 있어요 (켠 것을 모두 만족하는 계정만 보여요)")
                b.setChecked(name in extras)
                b.toggled.connect(lambda _on: self._render())
            self.filter_btns[name] = b
            self.filter_labels[name] = label
            return b

        # 1) 상태: 하나만 (상태 색)
        row = self._filter_row("상태")
        for name in STATUS_FILTERS:
            col = status_color(name) if name != "전체" else ""
            row.addWidget(make(name, name, self._chip_css(col, surface, col) if col else ""))
        # 2) 게임별: 용도 색으로 묶은 칸 [게임 | 가능 | 정지]
        row = self._filter_row("게임")
        for g in GAMES:
            bg, fg = game_colors(g)
            box = QFrame()
            box.setObjectName("gameFilter")
            box.setStyleSheet(f"QFrame#gameFilter {{ border:1px solid {bg}; border-radius:{px(17)}px; background:transparent; }}")
            h = QHBoxLayout(box)
            h.setContentsMargins(px(3), px(2), px(3), px(2))
            h.setSpacing(px(4))
            tag = QLabel(g)
            tag.setStyleSheet(f"background:{bg}; color:{fg}; border-radius:{px(12)}px; padding:{px(3)}px {px(10)}px; font-weight:bold;")
            h.addWidget(tag)
            h.addWidget(make(f"{g}가능", "가능", self._chip_css(bg, fg)))
            h.addWidget(make(f"{g}정지", "정지", self._chip_css(T("danger"), surface, T("danger"))))
            row.addWidget(box)
        # 3) 기타
        row = self._filter_row("기타")
        for name in extra_filter_names():
            if name in {f"{g}{k}" for g in GAMES for k in ("가능", "정지")}:
                continue
            danger = name in (BAN_USE_FILTER, "삭제 요청")
            row.addWidget(make(name, name, self._chip_css(T("danger"), surface, T("danger")) if danger else ""))
        (self.filter_btns.get(current) or self.filter_btns["전체"]).setChecked(True)
        if "삭제 요청" in self.filter_btns:
            self.filter_btns["삭제 요청"].setVisible(self.repo.me.is_admin and self.repo.is_cloud)

    def _apply_counts(self) -> None:
        for name, b in self.filter_btns.items():
            if name in self._counts:
                b.setText(f"{self.filter_labels.get(name, name)} {self._counts[name]}")

    def _status_filter(self) -> str:
        idx = self.filter_group.checkedId()
        return self.filters[idx] if 0 <= idx < len(self.filters) else "전체"

    def _extra_filters(self) -> set[str]:
        return {n for n, b in self.filter_btns.items() if n not in STATUS_FILTERS and b.isChecked()}

    def _set_extras(self, on: set[str]) -> None:
        """여러 개 필터를 한꺼번에 바꾸고 한 번만 다시 그린다."""
        for n, b in self.filter_btns.items():
            if n not in STATUS_FILTERS and b.isChecked() != (n in on):
                b.blockSignals(True)
                b.setChecked(n in on)
                b.blockSignals(False)

    def _status_clicked(self, _id: int) -> None:
        """[전체]를 누르면 켜 둔 다른 필터도 모두 끈다."""
        if self._status_filter() == "전체":
            self._set_extras(set())
        self._render()

    def _only_filter(self, name: str) -> None:
        """알림 줄을 눌렀을 때: 그 필터 하나만 보기."""
        self.filter_btns["전체"].setChecked(True)
        self._set_extras({name})
        self._render()

    def games_changed(self) -> None:
        """게임 목록이 바뀌었을 때: 필터 버튼과 표 열을 다시 만든다."""
        self.clicks.clear()
        self._build_filters()
        if self.accs:
            self.show_data((self.accs, None))   # 받아 둔 데이터로 다시 그리기 (새 내용은 뒤에서 읽음)

    def _tests(self) -> dict:
        t = {
            "전체": lambda a: True,
            STATUS_AVAILABLE: lambda a: a.assignable,
            STATUS_IN_USE: lambda a: bool(a.location),
            STATUS_BANNED: lambda a: a.status == STATUS_BANNED,
            STATUS_AUTH: lambda a: a.auth_blocked,
            STATUS_WITHDRAWN: lambda a: a.withdrawn,
            BAN_USE_FILTER: lambda a: bool(a.banned_uses()),
            "OTP 있음": lambda a: a.has_otp,
            "지정PC": lambda a: a.fixed_pc,
            "중복 의심": lambda a: a.id in self.dups,
            "삭제 요청": lambda a: a.delete_requested,
        }
        for g in GAMES:
            t[f"{g}정지"] = lambda a, g=g: a.ban(g).active()
            # 그 게임을 할 수 있는 계정: 그 게임이 정지가 아니고, 탈퇴·인증불가·삭제 요청이 아님 (자리에 있어도 포함)
            t[f"{g}가능"] = lambda a, g=g: a.usable and not a.ban(g).active()
        return t

    def _manage_games(self) -> None:
        dlg = GamesDialog(list(GAMES), self)
        if not dlg.exec() or dlg.games == list(GAMES):
            return
        if run_safely(self, self.repo.save_games, dlg.games):
            set_games(dlg.games)
            rebuild_columns()
            self.games_changed_signal.emit()

    def refresh(self) -> None:
        self.show_data(self.fetch())

    def _after_change(self) -> None:
        """저장한 뒤: 다시 읽기는 뒤에서 (화면이 멈추지 않게)."""
        self.changed.emit()
        reload_async(self)

    def fetch(self):
        """서버에서 읽기만 (뒤 작업 줄에서 불러도 됨). 읽기 시작할 때의 '내 고치기 번호'도 같이."""
        seq = self._edit_seq
        names = {w.id: w.display_name for w in self.repo.list_workers()} if self.show_worker else None
        return self.repo.list_accounts(), names, seq

    def show_data(self, data) -> None:
        accs, names = data[0], data[1]
        if len(data) > 2 and (data[2] != self._edit_seq or self._busy_ops):
            return   # 읽는 사이에 내가 또 고침 → 예전 결과 (화면엔 이미 새 내용이 있음)
        if is_editing(self.table):
            self._held = data   # 입력하던 글자가 사라지지 않게 다 고친 뒤에 보여 준다
            return
        self._held = None
        self.accs = accs
        if names is not None:
            self.worker_names = names
        keys = Counter(norm_login(a.login_id) for a in self.accs)
        self.dups = {a.id for a in self.accs if keys[norm_login(a.login_id)] > 1}
        tests = self._tests()
        n = {name: sum(1 for a in self.accs if tests[name](a)) for name in self.filters}
        self._counts = n
        req = n["삭제 요청"]
        self.req_banner.setVisible(bool(req) and self.repo.me.is_admin)
        self.req_banner.setText(f"<b>근무자가 삭제를 요청한 계정이 {req}개 있어요.</b> "
                                f"눌러서 확인하고, 계정을 고른 뒤 아래 <b>삭제 승인</b> 또는 <b>삭제 거절</b>을 누르세요.")
        bad = n[BAN_USE_FILTER]
        self.ban_banner.setVisible(bool(bad))
        self.ban_banner.setText(f"<span style='color:{T('danger')}'><b>{WARN} 정지된 게임을 용도로 쓰고 있는 계정이 {bad}개 있어요.</b></span> "
                                f"게임 종류(용도)를 다른 게임으로 바꿔 주세요. 눌러서 그 계정만 보기")
        self._apply_counts()
        self._render()

    def _show_held(self) -> None:
        data, self._held = self._held, None
        if data is not None:
            self.show_data(data)

    def _visible(self) -> list[Account]:
        q = self.search.text().strip().lower()
        tests = self._tests()
        on = [tests.get(self._status_filter(), lambda a: True)] + [tests[n] for n in self._extra_filters() if n in tests]
        out = [a for a in self.accs if all(t(a) for t in on) and (not q or q in a.search_text())]
        # 사용중 → 사용가능 → 정지 → 인증불가 → 탈퇴 순, 그 안에서는 명의자순
        order = {STATUS_IN_USE: 0, STATUS_AVAILABLE: 1, STATUS_BANNED: 2, STATUS_AUTH: 3, STATUS_WITHDRAWN: 4}
        out.sort(key=lambda a: (order.get(a.status, 9), a.owner, a.login_id))
        return out

    def _render(self) -> None:
        rows = self._visible()
        self.table.setSortingEnabled(False)
        if self.table.columnCount() != len(ACCOUNT_COLUMNS) or \
                self.table.horizontalHeaderItem(len(ACCOUNT_COLUMNS) - 1).text() != ACCOUNT_COLUMNS[-1]:
            self.table.setColumnCount(len(ACCOUNT_COLUMNS))
        self.table.setHorizontalHeaderLabels(ACCOUNT_COLUMNS)
        self.table.setRowCount(len(rows))
        bold = self.nav.bold_font()
        for r, a in enumerate(rows):
            fill_account_cells(self.table, r, 0, a, self.show_pw, self.worker_names, bold)
        self.table.setSortingEnabled(True)
        cap_widths(self.table, 0, self.nav.zoom)
        self.tzoom_btn.setText(self.nav.label())
        self.count_label.setText(f"{len(rows)}개 표시 · 칸: 한 번 = 바로 수정, 두 번 = 수정 창"
                                 " · 캐릭터 칸: 한 번 = 고르기, 두 번 = 바로 수정, 세 번 = 캐릭터 창")
        self.count_label.setToolTip("바로 수정할 때: Enter = 저장, Esc = 취소\n캐릭터 칸은 고른 칸을 한 번 더 눌러도 바로 수정돼요")

    # ---------------------------------------------------------------- 칸 바로 고치기
    def _row_account(self, r: int) -> Account | None:
        it = self.table.item(r, 0)
        aid = it.data(ID_ROLE) if it else None
        return next((x for x in self.accs if x.id == aid), None) if aid is not None else None

    def _can_inline(self, c: int) -> bool:
        return self.repo.me.can("can_edit_account") and inline_target(c) is not None

    def _char_key(self, r: int, c: int):
        if c not in CHAR_COLS:
            return None
        it = self.table.item(r, 0)
        return it.data(ID_ROLE) if it else None

    def _pick_char(self, r: int, c: int) -> None:
        self.table.setCurrentCell(r, c)

    def _edit_char(self, r: int, c: int) -> None:
        a = self._row_account(r)
        it = self.table.item(r, c)
        if self._can_inline(c) and a and not a.delete_requested and it is not None:
            self.table.editItem(it)

    def _use_menu(self, r: int):
        """용도 칸을 눌렀을 때의 메뉴 (자리에 없거나 권한이 없으면 None)."""
        a = self._row_account(r)
        if a is None or not a.locations or not self.repo.me.can("can_view_workplace"):
            return None
        return usage_menu(self, a, a.locations, lambda loc, g: self._set_use(a.id, loc, g))

    def _set_use(self, aid: int, loc: Location, game: str) -> None:
        """자리의 용도 바꾸기: 화면은 바로, 서버 저장은 뒤에서."""
        a = next((x for x in self.accs if x.id == aid), None)
        cur = next((x for x in a.locations if (x.pc_id, x.slot) == (loc.pc_id, loc.slot)), None) if a else None
        if cur is None or cur.game == game or not confirm_banned_game(self, a, game):
            return
        old, cur.game = cur.game, game
        self._send(lambda: self.repo.set_slot_game(cur.pc_id, cur.slot, aid, old, game))

    def _cell_clicked(self, r: int, c: int) -> None:
        """한 번 누르면 그 칸만 바로 고치기 (고칠 수 없는 칸은 그 줄만 골라짐). 용도 칸은 게임 고르기."""
        if c == USE_COL:
            m = self._use_menu(r)
            if m:
                m.popup(self.table.viewport().mapToGlobal(
                    self.table.visualRect(self.table.model().index(r, c)).bottomLeft()))
            return
        if c in ACC_FLAG:
            a = self._row_account(r)
            if a is None or a.delete_requested or not self.repo.me.can("can_edit_account"):
                return
            aid, fld = a.id, ACC_FLAG[c]
            flag_menu(self, a, fld, lambda v: self._save_flag(aid, fld, v)).popup(self.table.viewport().mapToGlobal(
                self.table.visualRect(self.table.model().index(r, c)).bottomLeft()))
            return
        if not self._can_inline(c):
            return
        a = self._row_account(r)
        if a is None or a.delete_requested:
            return
        it = self.table.item(r, c)
        if it is not None:
            self.table.editItem(it)

    def _raw_value(self, r: int, c: int) -> str:
        a, target = self._row_account(r), inline_target(c)
        return inline_value(a, target) if a and target else ""

    def _commit_cell(self, r: int, c: int, text: str) -> None:
        a, target = self._row_account(r), inline_target(c)
        if a is None or target is None:
            return
        aid = a.id
        QTimer.singleShot(0, lambda: self._save_inline(aid, target, text))   # 고치기 칸이 닫힌 뒤에

    def _save_inline(self, aid: int, target, text: str) -> None:
        """화면은 바로 바꾸고, 서버 저장은 뒤에서. 실패하면 알려 주고 서버 내용으로 되돌린다."""
        i = next((k for k, x in enumerate(self.accs) if x.id == aid), None)
        if i is None:
            return
        old = self.accs[i]
        q = inline_apply(old, target, text)
        if q is None:
            return
        if target == ("field", "login_id") and not q.login_id:
            QMessageBox.information(self, "아이디", "아이디는 비울 수 없어요.")
            self._render()
            return
        send = copy.deepcopy(q)            # 서버로 보낼 것 (지금 버전으로)
        q.version = old.version + 1        # 서버가 저장하면 버전이 1 오름 → 연달아 고쳐도 충돌 안 나게 미리 맞춤
        self.accs[i] = q
        self._send(lambda: self.repo.save_account(send))

    def _save_flag(self, aid: int, field: str, value: bool) -> None:
        """OTP / 지정PC 바꾸기: 화면은 바로, 서버 저장은 뒤에서."""
        i = next((k for k, x in enumerate(self.accs) if x.id == aid), None)
        q = flag_apply(self.accs[i], field, value) if i is not None else None
        if q is None:
            return
        send = copy.deepcopy(q)
        q.version = self.accs[i].version + 1
        self.accs[i] = q
        self._send(lambda: self.repo.save_account(send))

    def _send(self, fn) -> None:
        """바꾼 화면을 그리고 서버 저장은 뒤에서. 실패하면 알려 주고 서버 내용으로 되돌린다."""
        self._edit_seq += 1
        self._busy_ops += 1
        self.show_data((self.accs, None))

        def ok(_r) -> None:
            self._busy_ops -= 1
            if not self._busy_ops:
                self._after_change()

        def fail(e) -> None:
            self._busy_ops -= 1
            self._edit_seq += 1
            QMessageBox.warning(self, "저장 안 됨", (str(e) if isinstance(e, RepoError) else f"오류: {e}")
                                + "\n\n서버에 저장되지 않아서 원래대로 되돌려요.")
            if not self._busy_ops:
                reload_async(self)
        bg().run(self.repo, fn, ok, fail)

    def _open_dialog(self, r: int, c: int) -> None:
        """캐릭터 칸(세 번 누름)은 캐릭터 창, 나머지(두 번 누름)는 계정 수정 창."""
        a = self._row_account(r)
        if a is None:
            return
        self.table.selectRow(r)
        if c in CHAR_COLS:
            if CharacterDialog(self.repo, a, CHAR_COLS[c], self).exec():
                self._after_change()
            return
        if AccountDialog(self.repo, a, self).exec():
            self._after_change()

    def _current(self) -> Account | None:
        r = self.table.currentRow()
        if r < 0:
            return None
        it = self.table.item(r, 0)
        aid = it.data(ID_ROLE) if it else None
        return next((a for a in self.accs if a.id == aid), None)

    def _add(self) -> None:
        if AccountDialog(self.repo, None, self).exec():
            self._after_change()

    def _edit(self) -> None:
        a = self._current()
        if not a:
            return
        if AccountDialog(self.repo, a, self).exec():
            self._after_change()

    def _delete(self) -> None:
        a = self._current()
        if not a:
            return
        if self.repo.is_cloud and not self.repo.me.is_admin:
            msg = (f"[{a.provider}] {a.login_id} ({a.owner}) 계정 삭제를 요청할까요?\n"
                   "목록에서는 바로 사라지고, 관리자가 승인하면 완전히 지워져요.\n"
                   "관리자가 거절하면 다시 나타나요.")
            if QMessageBox.question(self, "삭제 요청", msg) == QMessageBox.Yes:
                if run_safely(self, self.repo.delete_account, a.id):
                    self._after_change()
            return
        msg = f"[{a.provider}] {a.login_id} ({a.owner}) 계정을 삭제할까요?\n삭제하면 되돌릴 수 없어요."
        if a.location:
            msg += f"\n{a.location_text()}에서도 빠져요."
        msg += "\n\n그만 쓰는 계정이면 삭제 대신 '탈퇴'로 표시하는 방법도 있어요."
        if QMessageBox.question(self, "계정 삭제", msg) == QMessageBox.Yes:
            if run_safely(self, self.repo.delete_account, a.id):
                self._after_change()

    def _approve(self) -> None:
        a = self._current()
        if not a or not a.delete_requested:
            QMessageBox.information(self, "삭제 승인", "'삭제 요청' 상태인 계정을 고르세요.")
            return
        if QMessageBox.question(self, "삭제 승인",
                                f"[{a.provider}] {a.login_id} ({a.owner}) 계정을 완전히 삭제할까요?\n되돌릴 수 없어요.") \
                == QMessageBox.Yes and run_safely(self, self.repo.approve_delete, a.id):
            self._after_change()

    def _reject(self) -> None:
        a = self._current()
        if not a or not a.delete_requested:
            QMessageBox.information(self, "삭제 거절", "'삭제 요청' 상태인 계정을 고르세요.")
            return
        if run_safely(self, self.repo.reject_delete, a.id):
            QMessageBox.information(self, "삭제 거절",
                                    "삭제 요청을 거절했어요. 근무자 화면에 다시 보여요.\n"
                                    "원래 들어 있던 자리가 비어 있으면 그 자리로 되돌려 놓았어요.")
            self._after_change()

    def _copy(self, what: str) -> None:
        a = self._current()
        if a:
            copy_text(a.login_id if what == "id" else a.password)

    def _toggle_pw(self, on: bool) -> None:
        self.show_pw = on
        self.pw_btn.setText("비번 가리기" if on else "비번 보기")
        self._render()
