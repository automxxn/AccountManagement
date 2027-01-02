"""작업장 화면: 컴퓨터를 한 줄에 한 대씩 나열하고, 오른쪽 패널에서 자리 정보 확인/계정 넣기."""
from __future__ import annotations

import copy
import html
import json

from PySide6.QtCore import QEvent, QItemSelection, QItemSelectionModel, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QKeySequence, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QInputDialog, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox, QScrollArea, QSizePolicy, QStyle, QTableWidget, QTableWidgetItem, QVBoxLayout,
    QWidget,
)

from .. import logsetup
from ..db import RepoError
from ..models import GAMES, PC, PROVIDERS, Account, Location, format_phone, place_violation
from .common import (
    NO_USE, WARN, FlowLayout, GridDelegate, StatCard, T, badge, button, confirm_banned_game, copy_text, game_colors, label, muted,
    page_header, px, run_safely, style_table, use_chips, vline,
)
from .agents import cloud_id, latest_names, live_devices, now_cloud
from .bg import bg
from .connect import settings
from .dialogs import AccountDialog, CharacterDialog, PcDialog
from .sheet import (
    ACC_CHAR, ACC_FLAG, ACCOUNT_COLUMNS, GROUP_END_ROLE, ID_ROLE, USE_COL, CharClicks, SheetNav, cap_widths, fill_account_cells,
    flag_apply, flag_menu, inline_apply, inline_target, inline_value, is_editing, usage_menu,
)

PC_FILTERS = ["모든 컴퓨터", "빈 자리가 있는 컴퓨터", "정지 계정이 있는 컴퓨터", "정지된 게임 용도 자리가 있는 컴퓨터"]
BAN_USE_MODE = 3   # 위 목록에서 '정지된 게임 용도' 순서
MIN_SLOTS = 2  # 컴퓨터마다 기본 자리 수 (이 밑으로는 줄일 수 없음)
PC_COLUMNS = ["번호", "컴퓨터", "LD클라우드", "AnyDesk", "AnyDesk 암호", "MAC", "공인 IP", "자리"]
PC_INFO_COLS = range(0, 7)  # 컴퓨터 정보 칸 (자리 줄끼리 세로로 합침)
NET_COLS = (5, 6)           # MAC, 공인 IP: 실행기가 알려 준 값 (보기·복사만)
# 작업장 보기: 전체 / PC 정보 / 계정 정보. 계정 열은 게임 목록에 따라 바뀌므로 이름으로 정한다
VIEWS = ["전체 보기", "PC 정보", "계정 정보"]
PC_VIEW_ACC = {"상태", "용도"}             # PC 정보 보기에서도 보이는 계정 열
ACC_VIEW_PC = {"번호", "컴퓨터", "자리"}    # 계정 정보 보기에서도 보이는 컴퓨터 열
# 더블클릭으로 바로 수정, Ctrl+C/V. LD클라우드는 더블클릭하면 고르는 창이 뜬다
EDIT_COLS = {1: "name", 3: "anydesk_id", 4: "anydesk_pw"}
CLOUD_COL = 2               # LD클라우드: 연결된 실행기가 여는 클라우드 (지금 이름으로)
REAL_ROLE = Qt.UserRole + 2         # 가려진 칸(암호)의 실제 값
GAP_ROLE = Qt.UserRole + 3          # 컴퓨터 사이 간격 줄
GROUP_START_ROLE = Qt.UserRole + 4  # 컴퓨터 칸의 첫 줄 (위쪽 테두리)
EMPTY_ROLE = Qt.UserRole + 40       # 빈 자리의 계정 칸들 (안내 글은 BlockTable이 칸들에 걸쳐 그림)
OFF = len(PC_COLUMNS)  # 계정 열이 시작하는 위치


def all_headers() -> list[str]:
    """[컴퓨터 정보 | 자리 | 계정 열]. 계정 열은 게임 목록에 따라 바뀐다."""
    return PC_COLUMNS + ACCOUNT_COLUMNS


def _repolish(w: QWidget) -> None:
    w.style().unpolish(w)
    w.style().polish(w)


def _shrinkable(w: QLabel) -> QLabel:
    """좁으면 글자를 잘라서라도 줄 폭을 지킨다."""
    w.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    w.setMinimumWidth(0)
    return w


def char_line(acc: Account, compact: bool = False) -> str:
    """'메랜: 닉 104 프리 · 플래닛: 없음' (게임별 대표 캐릭터). compact면 캐릭터 있는 게임만."""
    parts = []
    for game in GAMES:
        m = acc.main(game)
        more = len(acc.chars(game)) - 1
        if m:
            parts.append(f"{game}: {m.text()}" + (f" 외 {more}" if more > 0 else ""))
        elif not compact:
            parts.append(f"{game}: 없음")
    return "   ·   ".join(parts) if parts else "캐릭터 없음"


class SheetDelegate(GridDelegate):
    """작업장 시트 칸 그리기 + 바로 수정.
    - 간격 줄은 비워 두고, 블록(컴퓨터) 안쪽 칸만 바탕을 칠한다 (테두리는 BlockTable이 그림)
    - 수정할 때는 가려진 값(암호)이 아니라 실제 값을 보여주고, 끝나면 on_commit으로 저장한다
    """

    def __init__(self, parent, on_commit):
        super().__init__(parent)
        self.on_commit = on_commit
        self._char = False   # 지금 고치는 칸이 캐릭터 칸인지

    def createEditor(self, parent, option, index):
        ed = QLineEdit(parent)
        ed.setFrame(False)
        self._char = index.column() >= OFF
        ed.installEventFilter(self)
        return ed

    def eventFilter(self, obj, ev) -> bool:
        if self._char and isinstance(obj, QLineEdit) and self.parent().char_clicks.editor_press(self, obj, ev):
            return True
        return super().eventFilter(obj, ev)

    def paint(self, painter, option, index) -> None:
        if index.data(GAP_ROLE):
            return  # 간격 줄: 아무것도 안 그림 → 페이지 바탕
        painter.fillRect(option.rect, QColor(T("table_bg")))  # 블록 안쪽 바탕
        if index.data(EMPTY_ROLE):   # 빈 자리: 세로 구분선 없이 바탕과 아래 줄만
            r = option.rect
            if option.state & QStyle.State_Selected:
                painter.fillRect(r, QColor(T("accent_soft")))
            painter.fillRect(r.left(), r.bottom() - 1, r.width(), 2, QColor(T("row_line")))
            return
        super().paint(painter, option, index)

    def setEditorData(self, editor, index) -> None:
        real = index.data(REAL_ROLE)
        editor.setText(real if real is not None else (index.data() or ""))
        editor.selectAll()

    def setModelData(self, editor, model, index) -> None:
        if index.column() >= OFF:
            self.parent().commit_char(index.data(ID_ROLE), index.column() - OFF, editor.text())
        else:
            self.on_commit(index.row(), index.column(), editor.text())


class BlockTable(QTableWidget):
    """컴퓨터마다 둥근 테두리 블록으로 묶어 그리는 표. 열은 맨 위 제목 줄과 그대로 맞는다."""

    RADIUS = 10

    def __init__(self, rows: int, cols: int):
        super().__init__(rows, cols)
        self.blocks: list[tuple[int, int]] = []  # (첫 줄, 마지막 줄)
        self.active_block: tuple[int, int] | None = None
        self.empties: dict[int, tuple[str, str]] = {}  # 빈 자리 줄 → (안내 글, 색)

    def _empty_span(self) -> tuple[int, int] | None:
        """빈 자리 안내 글을 쓸 가로 범위: 화면에서 이어져 있는 계정 칸 묶음 중 가장 넓은 곳."""
        hh = self.horizontalHeader()
        best = cur = None
        for v in range(hh.count()):
            c = hh.logicalIndex(v)
            if self.isColumnHidden(c):
                continue
            if c < OFF:
                cur = None
                continue
            x, w = self.columnViewportPosition(c), self.columnWidth(c)
            cur = (cur[0], x + w) if cur else (x, x + w)
            if best is None or cur[1] - cur[0] > best[1] - best[0]:
                best = cur
        return best

    def _paint_empties(self) -> None:
        span = self._empty_span() if self.empties else None
        if span is None:
            return
        p = QPainter(self.viewport())
        p.setFont(self.font())
        pad = px(GridDelegate.PAD)
        for r, (text, color) in self.empties.items():
            y, h = self.rowViewportPosition(r), self.rowHeight(r)
            if y + h < 0 or y > self.viewport().height():
                continue
            rect = QRectF(span[0] + pad, y, span[1] - span[0] - 2 * pad, h)
            p.setPen(QColor(color))
            p.drawText(rect, Qt.AlignVCenter | Qt.AlignLeft, p.fontMetrics().elidedText(text, Qt.ElideRight, int(rect.width())))
        p.end()

    def paintEvent(self, e) -> None:
        super().paintEvent(e)
        self._paint_empties()
        cols = [c for c in range(self.columnCount()) if not self.isColumnHidden(c)]
        if not cols or not self.blocks:
            return
        left = min(self.columnViewportPosition(c) for c in cols)
        right = max(self.columnViewportPosition(c) + self.columnWidth(c) for c in cols)
        p = QPainter(self.viewport())
        p.setRenderHint(QPainter.Antialiasing)
        bg = QColor(T("bg"))
        rad = px(self.RADIUS)
        for a, b in self.blocks:
            top = self.rowViewportPosition(a)
            bottom = self.rowViewportPosition(b) + self.rowHeight(b)
            if bottom < 0 or top > self.viewport().height():
                continue
            rect = QRectF(left + 0.5, top + 0.5, right - left - 1, bottom - top - 1)
            outer = QPainterPath()
            outer.addRect(QRectF(rect).adjusted(-1, -1, 1, 1))
            rounded = QPainterPath()
            rounded.addRoundedRect(rect, rad, rad)
            p.fillPath(outer.subtracted(rounded), bg)  # 네 모서리를 둥글게 깎는다
            active = self.active_block == (a, b)
            p.setPen(QPen(QColor(T("accent") if active else T("group_line")), 2 if active else 1.2))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(rect, rad, rad)
        p.end()


class ColumnsDialog(QDialog):
    """작업장 표의 열 순서와 숨기기/보이기를 한 번에 정하는 창."""

    def __init__(self, names: list[str], hidden: set[str], parent=None):
        super().__init__(parent)
        self.setWindowTitle("열 설정")
        self.resize(px(440), px(640))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(20), px(16), px(20), px(16))
        hint = QLabel("체크를 끄면 그 열이 숨겨져요. 줄을 끌거나 ▲▼로 순서를 바꾸세요.\n위에 있을수록 표에서 왼쪽에 나와요. 이 컴퓨터에만 적용돼요.")
        hint.setWordWrap(True)
        hint.setObjectName("help")
        lay.addWidget(hint)
        self.list = QListWidget()
        self.list.setObjectName("pickList")
        self.list.setDragDropMode(QAbstractItemView.InternalMove)
        self.list.setDefaultDropAction(Qt.MoveAction)
        mid = QHBoxLayout()
        mid.addWidget(self.list, 1)
        side = QVBoxLayout()
        side.addWidget(button("▲ 위로", "", lambda: self._move(-1)))
        side.addWidget(button("▼ 아래로", "", lambda: self._move(1)))
        side.addSpacing(px(12))
        side.addWidget(button("모두 보이기", "", self._show_all))
        side.addWidget(button("처음대로", "", lambda: self._fill(all_headers(), set()), "순서와 숨긴 열을 처음 상태로"))
        side.addStretch(1)
        mid.addLayout(side)
        lay.addLayout(mid, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(button("저장", "primary", self.accept))
        row.addWidget(button("취소", "", self.reject))
        lay.addLayout(row)
        self._fill(names, hidden)

    def _fill(self, names, hidden) -> None:
        self.list.clear()
        for n in names:
            it = QListWidgetItem(n)
            it.setFlags((it.flags() | Qt.ItemIsUserCheckable) & ~Qt.ItemIsDropEnabled)   # 다른 줄 '위에' 놓아 덮어쓰지 않게
            it.setCheckState(Qt.Unchecked if n in hidden else Qt.Checked)
            self.list.addItem(it)

    def _items(self) -> list[QListWidgetItem]:
        return [self.list.item(i) for i in range(self.list.count())]

    def _move(self, d: int) -> None:
        r = self.list.currentRow()
        if r >= 0 and 0 <= r + d < self.list.count():
            self.list.insertItem(r + d, self.list.takeItem(r))
            self.list.setCurrentRow(r + d)

    def _show_all(self) -> None:
        for it in self._items():
            it.setCheckState(Qt.Checked)

    def order(self) -> list[str]:
        return [it.text() for it in self._items()]

    def hidden(self) -> list[str]:
        return [it.text() for it in self._items() if it.checkState() != Qt.Checked]

    def accept(self) -> None:
        if len(self.hidden()) == self.list.count():
            QMessageBox.information(self, "열 설정", "열을 하나 이상은 보이게 해 주세요.")
            return
        super().accept()


class WorkplaceTab(QWidget):
    changed = Signal()

    def __init__(self, repo):
        super().__init__()
        self.setObjectName("page")
        self.repo = repo
        self.pcs: list[PC] = []
        self.accs: dict[int, Account] = {}
        self.selected: tuple[int, int] | None = None
        self.selected_cell: tuple[int, int] | None = None  # (컴퓨터 id, 열): 컴퓨터 정보 칸 하나를 고른 경우
        self.worker_names: dict[str | None, str] = {}  # 클라우드 관리자에게만 담당자 표시
        self.agents: dict[int, object] = {}   # 컴퓨터 id → 연결된 실행기 (MAC·공인 IP 표시용)
        self.agent_list: list = []            # 모든 실행기 (연결 대기 포함): 클라우드 이름·목록용
        self.cloud_names: dict[str, str] = {}  # LD 기기 번호 → 지금 이름
        self.live_ids: set[str] = set()        # 지금 LD에 있는 기기 번호
        self._edit_seq = 0     # 내가 바꿀 때마다 +1 (뒤에서 읽어 온 예전 결과를 버리려고)
        self._busy_ops = 0     # 서버에 보내 놓고 답을 기다리는 내 변경 수

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 20)
        root.setSpacing(16)
        root.addWidget(page_header("작업장", "컴퓨터마다 어떤 계정이 들어 있는지 보고, 빈 자리에 계정을 넣어요"))

        stats = QHBoxLayout()
        stats.setSpacing(12)
        self.stat_pc = StatCard("컴퓨터")
        self.stat_empty = StatCard("빈 자리")
        self.stat_avail = StatCard("넣을 수 있는 계정", "accent")   # 사용가능과 같은 파란색
        self.stat_ban = StatCard("모든 게임 정지", "danger")
        for s in (self.stat_pc, self.stat_empty, self.stat_avail, self.stat_ban):
            stats.addWidget(s)
        root.addLayout(stats)

        body = QHBoxLayout()
        body.setSpacing(20)

        # 왼쪽: 도구 막대 + 컴퓨터 목록
        left = QVBoxLayout()
        left.setSpacing(10)
        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.search = QLineEdit()
        self.search.setPlaceholderText("컴퓨터 번호, 이름, 명의자, 아이디, 닉네임으로 찾기")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._render_cards)
        self.filter = QComboBox()
        self.filter.addItems(PC_FILTERS)
        self.filter.currentIndexChanged.connect(self._render_cards)
        bar.addWidget(self.search, 1)
        bar.addWidget(self.filter)
        vrow = QHBoxLayout()      # 보기 전환: 전체 / PC 정보 / 계정 정보 (검색줄 위 한 줄)
        vrow.setSpacing(6)
        vrow.addWidget(muted("보기"))
        left.addLayout(vrow)
        self.view_group = QButtonGroup(self)
        self.view_group.setExclusive(True)
        try:
            view = int(settings().value("work_view", 0) or 0)
        except (TypeError, ValueError):
            view = 0
        tips = ["컴퓨터 정보와 계정 정보 열을 모두 보기",
                "번호·컴퓨터·LD클라우드·AnyDesk·암호·MAC·공인 IP·자리 + 상태·용도",
                "번호·컴퓨터·자리 + 계정 정보 열 전부 (명의자, 아이디, 캐릭터, 정지 …)"]
        for i, name in enumerate(VIEWS):
            vb = button(name, "chip", None, tips[i])
            vb.setCheckable(True)
            vb.setChecked(i == (view if 0 <= view < len(VIEWS) else 0))
            self.view_group.addButton(vb, i)
            vrow.addWidget(vb)
        vrow.addStretch(1)
        self.cols_btn = button("열 설정", "", self._open_columns, "열 순서 바꾸기 · 숨기기 · 다시 보이기")
        vrow.addWidget(self.cols_btn)
        self.view_group.idClicked.connect(self._set_view)
        self.pw_btn = button("비번 보기")
        self.pw_btn.setCheckable(True)
        self.pw_btn.toggled.connect(lambda on: (self.pw_btn.setText("비번 가리기" if on else "비번 보기"),
                                                self._render_cards()))
        bar.addWidget(self.pw_btn)
        if repo.me.can("can_add_pc"):
            bar.addWidget(button("+ 컴퓨터 추가", "primary", lambda: self.edit_pc(None)))
        left.addLayout(bar)

        # 시트: [컴퓨터 정보 | 자리 | 계정 화면과 같은 열]
        self.show_worker = False  # 담당 근무자 개념은 없앰
        self.table = BlockTable(0, len(all_headers()))
        self.table.setHorizontalHeaderLabels(all_headers())
        # 선택은 직접 정한다: 컴퓨터 정보 칸은 그 칸 하나, 자리는 그 줄의 자리+계정 칸만
        self.table.setSelectionBehavior(QAbstractItemView.SelectItems)
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        style_table(self.table)
        delegate = SheetDelegate(self.table, self._commit_pc_cell)
        delegate.closeEditor.connect(lambda *_: QTimer.singleShot(0, self._show_held))
        self.table.setItemDelegate(delegate)
        self.table.commit_char = self._commit_char
        self._held = None      # 칸을 고치는 동안 도착한 새 내용 (다 고친 뒤에 보여 줌)
        self.pick_game = ""    # 빈 자리에 넣을 때 고른 용도 (다음 자리에서도 기억)
        self.table.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        self.table.installEventFilter(self)  # Ctrl+C / Ctrl+V
        self.table.verticalHeader().setVisible(False)
        self.table.setWordWrap(False)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.Interactive)
        hh.setStretchLastSection(True)
        hh.setDefaultAlignment(Qt.AlignCenter)
        # 열 제목을 끌어서 순서를 자유롭게 바꾸고, 오른쪽 클릭으로 숨길 수 있다. 이 PC에 기억
        hh.setSectionsMovable(True)
        hh.sectionMoved.connect(self._col_moved)
        hh.setContextMenuPolicy(Qt.CustomContextMenu)
        hh.customContextMenuRequested.connect(self._header_menu)
        hh.setToolTip("열 제목을 끌면 순서가 바뀌어요 · 오른쪽 클릭: 숨기기 / 다시 보이기")
        self.table.cellClicked.connect(self._cell_clicked)
        self.table.cellDoubleClicked.connect(self._cell_double_clicked)
        self.table.setMouseTracking(True)
        self.table.cellEntered.connect(lambda r, c: None if self.nav.drag else self.table.viewport().setCursor(
            Qt.PointingHandCursor if (c - OFF == USE_COL or c - OFF in ACC_FLAG) and self._char_row(r) else Qt.ArrowCursor))
        self._row_map: list[tuple[int, int] | None] = []  # 줄 → (컴퓨터 id, 자리), 간격 줄은 None
        self.nav = SheetNav(self.table, "work_table_zoom", self._render_cards,
                            extra_css=" QTableWidget { border: none; background: transparent; }")
        self.clicks = CharClicks(self.table, self._char_key, self._pick_char, self._edit_char, self._open_char)
        # 정지된 게임을 용도로 쓰고 있는 자리 알림 (누르면 그 컴퓨터만 보기 + 첫 자리 고르기)
        self.ban_banner = QLabel()
        self.ban_banner.setObjectName("hintBox")
        self.ban_banner.setTextFormat(Qt.RichText)
        self.ban_banner.setWordWrap(True)
        self.ban_banner.setCursor(Qt.PointingHandCursor)
        self.ban_banner.setVisible(False)
        self.ban_banner.mousePressEvent = lambda e: self._show_ban_uses()
        left.addWidget(self.ban_banner)
        left.addWidget(self.table, 1)
        foot = QHBoxLayout()
        self.count_label = muted()
        foot.addWidget(self.count_label)
        foot.addSpacing(10)
        self.tzoom_btn = button("", "ghost", lambda: self.nav.set(1.0), "누르면 100%로")
        foot.addWidget(self.tzoom_btn)
        foot.addStretch(1)
        left.addLayout(foot)
        body.addLayout(left, 1)

        # 오른쪽: 자리 패널
        self.panel = QFrame()
        self.panel.setObjectName("panel")
        self.panel.setFixedWidth(px(380))
        pl = QVBoxLayout(self.panel)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(0)
        head = QFrame()
        head.setObjectName("panelHead")
        hl = QVBoxLayout(head)
        hl.setContentsMargins(20, 16, 20, 14)
        hl.setSpacing(2)
        self.panel_title = label("자리를 선택하세요", "title")
        self.panel_sub = muted("")
        self.panel_sub.setWordWrap(True)
        hl.addWidget(self.panel_title)
        hl.addWidget(self.panel_sub)
        pl.addWidget(head)
        self.panel_body = QWidget()
        self.panel_lay = QVBoxLayout(self.panel_body)
        self.panel_lay.setContentsMargins(20, 16, 20, 18)
        self.panel_lay.setSpacing(10)
        # 창이 작으면 칸 전체가 스크롤되고 (게임 버튼이 눌려 잘리지 않게), 아래 버튼(넣기·빼기 등)은 늘 보인다
        self.panel_body.setObjectName("scrollHost")
        self.panel_scroll = QScrollArea()
        self.panel_scroll.setWidgetResizable(True)
        self.panel_scroll.setFrameShape(QFrame.NoFrame)
        self.panel_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.panel_scroll.setWidget(self.panel_body)
        pl.addWidget(self.panel_scroll, 1)
        self.panel_foot = QWidget()
        self.foot_lay = QVBoxLayout(self.panel_foot)
        self.foot_lay.setContentsMargins(20, 10, 20, 18)
        self.foot_lay.setSpacing(10)
        pl.addWidget(self.panel_foot)
        self._panel_key = None
        body.addWidget(self.panel)
        root.addLayout(body, 1)

    # ---------------------------------------------------------------- 데이터
    def refresh(self) -> None:
        self.show_data(self.fetch())

    def fetch(self):
        """서버에서 읽기만 (뒤 작업 줄에서 불러도 됨). 읽기 시작할 때의 '내 변경 번호'도 같이."""
        seq = self._edit_seq
        names = ({w.id: w.display_name for w in self.repo.list_workers()}
                 if self.repo.is_cloud and self.repo.me.is_admin else None)
        return seq, self.repo.list_pcs(), self.repo.list_accounts(), names, self._fetch_agents()

    def _fetch_agents(self) -> list | None:
        """실행기들 (MAC·공인 IP, LD 클라우드 이름). 못 읽어도 작업장은 그대로 보이게 None."""
        fn = getattr(self.repo, "list_agents", None)
        if fn is None:
            return None
        try:
            return fn()
        except Exception:
            return None

    def show_data(self, data) -> None:
        seq, pcs, accs, names, agents = data
        if seq != self._edit_seq or self._busy_ops:
            return   # 읽는 사이에 내가 또 바꿈 → 이 결과는 예전 것 (화면엔 이미 새 내용이 있음)
        if is_editing(self.table):
            self._held = data   # 입력하던 글자가 사라지지 않게 다 고친 뒤에 보여 준다
            return
        self._held = None
        self.pcs = pcs
        self.accs = {a.id: a for a in accs}
        if names is not None:
            self.worker_names = names
        if agents is not None:
            self.agents = {a.pc_id: a for a in agents if a.pc_id}
            self.agent_list = agents
            self.cloud_names = latest_names(agents)
            self.live_ids = {cloud_id(d) for d in live_devices(agents, self.cloud_names)}
        self._redraw()

    def _show_held(self) -> None:
        data, self._held = self._held, None
        if data is not None:
            self.show_data(data)

    def _redraw(self) -> None:
        """가진 데이터로 화면만 다시 그리기 (서버 조회 없음)."""
        if self.selected:
            pc = self._pc(self.selected[0])
            if not pc or self.selected[1] > len(pc.slots):
                self.selected = None
        if self.selected_cell and not self._pc(self.selected_cell[0]):
            self.selected_cell = None
        self.stat_pc.set(len(self.pcs))
        self.stat_empty.set(sum(1 for p in self.pcs for x in p.slots if x is None))
        self.stat_avail.set(sum(1 for a in self.accs.values() if a.assignable))
        self.stat_ban.set(sum(1 for a in self.accs.values() if a.both_banned))
        bad = self._ban_use_slots()
        self.ban_banner.setVisible(bool(bad))
        if bad:
            self.ban_banner.setText(
                f"<span style='color:{T('danger')}'><b>{WARN} 정지된 게임을 용도로 쓰는 자리가 {len(bad)}개 있어요.</b></span> "
                "그 자리의 게임 종류(용도)를 다른 게임으로 바꿔 주세요. 눌러서 그 자리 보기")
        self._render_cards()
        self._render_panel()

    def games_changed(self) -> None:
        """게임 목록이 바뀌었을 때: 열과 패널을 다시 그린다."""
        self.clicks.clear()
        self._render_cards()
        self._render_panel()

    def restyle(self) -> None:
        """테마/배율이 바뀌었을 때 받아 둔 데이터로 다시 그린다 (서버 조회 없음)."""
        self.panel.setFixedWidth(px(380))
        self.nav.apply()  # 시트를 다시 그린다
        self._render_panel()

    def _pc(self, pc_id: int) -> PC | None:
        return next((p for p in self.pcs if p.id == pc_id), None)

    def _after_change(self) -> None:
        """서버에 저장한 뒤: 다시 읽기는 뒤에서 (화면이 멈추지 않게)."""
        self.changed.emit()
        self.reload_later()

    def reload_later(self) -> None:
        def fail(e):
            logsetup.log.warning("작업장 다시 읽기 실패: %s", e)
        bg().run(self.repo, self.fetch, self.show_data, fail)

    def _server(self, what: str, fn, *args) -> None:
        """화면은 이미 바꿔 둔 상태에서, 서버 저장은 뒤에서. 실패하면 알려 주고 서버 내용으로 되돌린다."""
        self._edit_seq += 1
        self._busy_ops += 1

        def ok(_r):
            self._busy_ops -= 1
            if not self._busy_ops:
                self.changed.emit()
                self.reload_later()   # 서버가 정한 최종 상태로 맞춰 둔다 (보통은 화면과 같음)

        def fail(e):
            self._busy_ops -= 1
            self._edit_seq += 1
            QMessageBox.warning(self, what, (str(e) if isinstance(e, RepoError) else f"오류: {e}")
                                + "\n\n서버에 저장되지 않아서 원래대로 되돌려요.")
            if not self._busy_ops:
                self.reload_later()
        bg().run(self.repo, lambda: fn(*args), ok, fail)

    # 서버 답을 기다리지 않고 화면부터 바꾸기
    def _sync_locations(self, *aids) -> None:
        """컴퓨터 자리 내용에 맞춰 그 계정들의 위치를 다시 계산한다."""
        for aid in aids:
            if aid in self.accs:
                self.accs[aid].locations = [Location(p.id, p.no, p.name, i, p.uses[i - 1]) for p in self.pcs
                                            for i, x in enumerate(p.slots, start=1) if x == aid]

    def _put_local(self, pc_id: int, slot: int, aid: int, game: str) -> None:
        pc = self._pc(pc_id)
        if pc is None or aid not in self.accs or not (1 <= slot <= len(pc.slots)):
            return
        pc.slots[slot - 1], pc.uses[slot - 1] = aid, game
        self._sync_locations(aid)

    def _take_local(self, pc_id: int, slot: int) -> None:
        pc = self._pc(pc_id)
        if pc is None or not (1 <= slot <= len(pc.slots)):
            return
        aid = pc.slots[slot - 1]
        pc.slots[slot - 1], pc.uses[slot - 1] = None, ""
        self._sync_locations(aid)

    def _swap_local(self, pc: PC, a: int, b: int) -> None:
        for x in (pc.slots, pc.uses):
            x[a - 1], x[b - 1] = x[b - 1], x[a - 1]
        self._sync_locations(pc.slots[a - 1], pc.slots[b - 1])

    # ---------------------------------------------------------------- 목록
    def _visible_pcs(self) -> list[PC]:
        q = self.search.text().strip().lower()
        mode = self.filter.currentIndex()
        out = []
        for pc in self.pcs:
            accs = [self.accs[a] for a in pc.slots if a and a in self.accs]
            if q:
                mac, ip, _ = self._net(pc)
                hay = f"{pc.no} {pc.name} {self._cloud(pc)[0]} {pc.anydesk_id} {mac} {ip}".lower() + " ".join(a.search_text() for a in accs)
                if q not in hay:
                    continue
            if mode == 1 and None not in pc.slots:
                continue
            if mode == 2 and not any(a.ban_labels() for a in accs):
                continue
            if mode == BAN_USE_MODE and not any(self._slot_banned(pc, i) for i in range(1, len(pc.slots) + 1)):
                continue
            out.append(pc)
        return out

    def _render_cards(self) -> None:
        """시트를 다시 그린다. 컴퓨터마다 자리 수만큼 줄을 만들고, 컴퓨터 정보 칸은 세로로 합친다."""
        t = self.table
        hpos, vpos = t.horizontalScrollBar().value(), t.verticalScrollBar().value()
        pcs = self._visible_pcs()
        t.clearSpans()
        t.clearContents()
        if t.columnCount() != len(all_headers()):
            t.setColumnCount(len(all_headers()))
        t.setHorizontalHeaderLabels(all_headers())
        self._apply_col_order()
        self._apply_view()
        t.setRowCount(sum(len(pc.slots) for pc in pcs) + len(pcs))
        bold = self.nav.bold_font()
        no_font = QFont(bold)
        no_font.setPixelSize(px(22 * self.nav.zoom))
        show_pw = self.pw_btn.isChecked()
        can_edit = self._can_edit_pc()
        can_char = self.repo.me.can("can_edit_account")
        ncols = t.columnCount()
        row_h = px(38 * self.nav.zoom)
        self._row_map = []
        r = 0
        blocks = []
        empties: dict[int, tuple[str, str]] = {}
        for k, pc in enumerate(pcs):
            if True:  # 블록 위 간격 줄
                for c in range(ncols):   # 칸을 합치지 않는다 (열 순서를 마음대로 바꿔도 되게)
                    gap = QTableWidgetItem("")
                    gap.setFlags(Qt.NoItemFlags)
                    gap.setData(GAP_ROLE, True)
                    t.setItem(r, c, gap)
                t.setRowHeight(r, px(14))
                self._row_map.append(None)
                r += 1
            start = r
            n = len(pc.slots)
            for i, aid in enumerate(pc.slots, start=1):
                self._row_map.append((pc.id, i))
                t.setRowHeight(r, row_h)
                end = {GROUP_END_ROLE: False}
                if i == 1:
                    pw = pc.anydesk_pw if show_pw else ("●" * 6 if pc.anydesk_pw else "")
                    mac, ip, when = self._net(pc)
                    cloud, cloud_color, cloud_tip = self._cloud(pc)
                    for c, v in enumerate([str(pc.no), pc.name, cloud, pc.anydesk_id, pw, mac, ip]):
                        it = QTableWidgetItem(v)
                        it.setTextAlignment(Qt.AlignCenter)
                        if c in NET_COLS:
                            it.setToolTip(f"실행기가 알려 준 값이에요 ({when}) · Ctrl+C 복사" if when
                                          else "연결된 실행기가 없어서 모르는 값이에요" if not v else "고정된 MAC · Ctrl+C 복사")
                        if c == CLOUD_COL:
                            it.setToolTip(cloud_tip)
                            if cloud_color:
                                it.setForeground(QColor(T(cloud_color)))
                        if c in EDIT_COLS:
                            it.setData(REAL_ROLE, getattr(pc, EDIT_COLS[c]))
                            it.setToolTip("더블클릭해서 바로 수정 · Ctrl+C 복사 · Ctrl+V 붙여넣기" if can_edit
                                          else "Ctrl+C 복사")
                        if c == 0:
                            it.setFont(no_font)  # 번호는 크게 (칸 너비는 그대로)
                            it.setForeground(QColor(T("accent_text")))
                            it.setToolTip(self._net_tip(pc))
                        t.setItem(r, c, it)
                slot_it = QTableWidgetItem(str(i))
                slot_it.setTextAlignment(Qt.AlignCenter)
                t.setItem(r, OFF - 1, slot_it)
                acc = self.accs.get(aid) if aid else None
                if acc:
                    fill_account_cells(t, r, OFF, acc, show_pw, self.worker_names, bold, end, [pc.uses[i - 1]])
                    for c in ACC_CHAR:   # 바로 고치기·복사는 "(대표 · 외 1)"을 뺀 진짜 값으로
                        t.item(r, OFF + c).setData(REAL_ROLE, inline_value(acc, inline_target(c)))
                else:
                    empties[r] = ("다른 담당자의 계정 사용 중" if aid else "비어 있음  ·  눌러서 계정 넣기",
                                  T("muted") if aid else T("accent_text"))
                    for c in range(OFF, ncols):
                        it = QTableWidgetItem("")
                        it.setData(EMPTY_ROLE, True)
                        t.setItem(r, c, it)
                # 바로 수정은 컴퓨터 정보 칸(EDIT_COLS)과 캐릭터 칸만
                for c in range(ncols):
                    it = t.item(r, c)
                    if it and not (can_edit and i == 1 and c in EDIT_COLS) \
                            and not (can_char and acc and not acc.delete_requested and c - OFF in ACC_CHAR):
                        it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                r += 1
            blocks.append((start, r - 1))
            if n > 1:
                for c in PC_INFO_COLS:
                    t.setSpan(start, c, n, 1)
        t.blocks = blocks
        t.empties = empties
        self._update_active_block()
        cap_widths(t, OFF, self.nav.zoom)
        # 합친 칸(컴퓨터 정보)은 자동 너비 계산에서 빠지므로 글자 길이로 직접 맞춘다
        fm = QFontMetrics(bold)
        pad = px(GridDelegate.PAD) * 2 + px(24)
        for c in range(OFF):
            texts = [all_headers()[c]] + [t.item(row, c).text() for row in range(t.rowCount())
                                        if t.item(row, c) and self._row_map[row]]
            t.setColumnWidth(c, max(fm.horizontalAdvance(x) for x in texts) + pad)
        self._apply_selection()
        t.horizontalScrollBar().setValue(hpos)
        t.verticalScrollBar().setValue(vpos)
        self.tzoom_btn.setText(self.nav.label())
        empty = sum(1 for pc in pcs for x in pc.slots if x is None)
        if pcs:
            self.count_label.setText(f"컴퓨터 {len(pcs)}대 표시 · 빈 자리 {empty}개")
        else:
            self.count_label.setText("조건에 맞는 컴퓨터가 없어요." if self.pcs else
                                     "아직 컴퓨터가 없어요. 엑셀을 가져오거나 컴퓨터를 추가하세요.")

    # ---- 보기 (전체 / PC 정보 / 계정 정보) ----
    def view(self) -> int:
        return max(0, self.view_group.checkedId())

    def _set_view(self, i: int) -> None:
        settings().setValue("work_view", i)
        self._render_cards()

    def _apply_view(self) -> None:
        """보기에 맞춰, 그리고 직접 숨긴 열을 숨긴다."""
        mode, t, mine = self.view(), self.table, self._hidden_cols()
        names = all_headers()
        by_view = [(mode == 1 and c >= OFF and name not in PC_VIEW_ACC) or
                   (mode == 2 and c < OFF and name not in ACC_VIEW_PC) for c, name in enumerate(names)]
        hides = [v or name in mine for v, name in zip(by_view, names)]
        if all(hides):   # 이 보기에서 볼 열을 모두 숨겨 둔 경우: 빈 표가 되지 않게 보기 기준으로만
            hides = by_view
        for c, hide in enumerate(hides):
            if t.isColumnHidden(c) != hide:
                t.setColumnHidden(c, hide)
        if self.selected_cell and hides[self.selected_cell[1]]:
            self.selected_cell = None   # 안 보이는 칸이 골라진 채로 남지 않게
        n = sum(1 for x in names if x in mine)
        self.cols_btn.setText(f"열 설정 (숨김 {n})" if n else "열 설정")

    # ---- 열 순서 · 숨기기 (작업장 표) ----
    COL_ORDER_KEY = "work_col_order"
    COL_HIDDEN_KEY = "work_col_hidden"

    def _names_setting(self, key: str) -> list[str]:
        try:
            v = json.loads(settings().value(key, "") or "[]")
            return [x for x in v if isinstance(x, str)]
        except (ValueError, TypeError):
            return []

    def _hidden_cols(self) -> set[str]:
        return set(self._names_setting(self.COL_HIDDEN_KEY))

    def _set_hidden(self, names) -> None:
        settings().setValue(self.COL_HIDDEN_KEY, json.dumps(list(names), ensure_ascii=False))
        self._render_cards()

    def _shown_order(self) -> list[str]:
        """지금 화면의 열 순서 (숨긴 열 포함)."""
        hh, names = self.table.horizontalHeader(), all_headers()
        return [names[hh.logicalIndex(v)] for v in range(hh.count())]

    def _open_columns(self) -> None:
        d = ColumnsDialog(self._shown_order(), self._hidden_cols(), self)
        if d.exec():
            settings().setValue(self.COL_ORDER_KEY, json.dumps(d.order(), ensure_ascii=False))
            self._set_hidden(d.hidden())

    def _saved_order(self) -> list[str]:
        return self._names_setting(self.COL_ORDER_KEY)

    def _apply_col_order(self) -> None:
        """기억해 둔 열 순서(제목 이름)를 지금 열에 적용. 새로 생긴 열은 원래 앞 열 바로 뒤에."""
        hh = self.table.horizontalHeader()
        names = all_headers()
        saved = {n: i for i, n in enumerate(self._saved_order())}
        key, prev = {}, -1.0
        for c, name in enumerate(names):
            prev = float(saved[name]) if name in saved else prev + 0.001
            key[c] = prev
        want = sorted(key, key=lambda c: (key[c], c))
        hh.blockSignals(True)
        for v, logical in enumerate(want):
            cur = hh.visualIndex(logical)
            if cur != v:
                hh.moveSection(cur, v)
        hh.blockSignals(False)

    def _col_moved(self, *_) -> None:
        settings().setValue(self.COL_ORDER_KEY, json.dumps(self._shown_order(), ensure_ascii=False))
        self.table.viewport().update()

    def _header_menu(self, pos) -> None:
        hh, names, hidden = self.table.horizontalHeader(), all_headers(), self._hidden_cols()
        c = hh.logicalIndexAt(pos)
        gone = [n for n in self._shown_order() if n in hidden]
        m = QMenu(self)
        if c >= 0:
            a = m.addAction(f"'{names[c]}' 열 숨기기", lambda: self._set_hidden([*gone, names[c]]))
            a.setEnabled(sum(not self.table.isColumnHidden(i) for i in range(len(names))) > 1)
        back = m.addMenu("숨긴 열 다시 보이기")
        back.setEnabled(bool(gone))
        for n in gone:
            back.addAction(n, lambda n=n: self._set_hidden([x for x in gone if x != n]))
        if len(gone) > 1:
            back.addSeparator()
            back.addAction("모두 보이기", lambda: self._set_hidden([]))
        m.addSeparator()
        m.addAction("열 설정...", self._open_columns)
        m.addAction("열 순서 처음대로", self._reset_order).setEnabled(bool(self._saved_order()))
        m.exec(hh.mapToGlobal(pos))

    def _reset_order(self) -> None:
        settings().remove(self.COL_ORDER_KEY)
        self._apply_col_order()
        self.table.viewport().update()

    def _cell_clicked(self, r: int, c: int) -> None:
        if r >= len(self._row_map) or not self._row_map[r]:
            return
        pc_id, slot = self._row_map[r]
        pc = self._pc(pc_id)
        aid = pc.slots[slot - 1] if pc else None
        if c in PC_INFO_COLS:
            self.select_pc_cell(pc_id, c)
            return
        self.select_slot(pc_id, slot, c)
        if c - OFF == USE_COL and aid in self.accs:
            self._use_menu(pc_id, slot).popup(self.table.viewport().mapToGlobal(
                self.table.visualRect(self.table.model().index(r, c)).bottomLeft()))
        elif c - OFF in ACC_FLAG and aid in self.accs and self.repo.me.can("can_edit_account"):
            fld = ACC_FLAG[c - OFF]
            flag_menu(self, self.accs[aid], fld, lambda v: self._save_flag(aid, fld, v)).popup(
                self.table.viewport().mapToGlobal(self.table.visualRect(self.table.model().index(r, c)).bottomLeft()))

    # ---- 캐릭터 칸: 한 번 = 고르기, 두 번 = 바로 고치기, 세 번 = 캐릭터 창
    def _char_row(self, r: int):
        """그 줄의 (컴퓨터 id, 자리). 볼 수 있는 계정이 든 자리가 아니면 None."""
        key = self._row_map[r] if 0 <= r < len(self._row_map) else None
        pc = self._pc(key[0]) if key else None
        return key if pc and key[1] <= len(pc.slots) and pc.slots[key[1] - 1] in self.accs else None

    def _char_key(self, r: int, c: int):
        return self._char_row(r) if c - OFF in ACC_CHAR else None

    def _pick_char(self, r: int, c: int) -> None:
        self.select_slot(*self._row_map[r], c)

    def _edit_char(self, r: int, c: int) -> None:
        it = self.table.item(r, c)
        if it is not None and it.flags() & Qt.ItemIsEditable:
            self.table.editItem(it)

    def _open_char(self, r: int, c: int) -> None:
        key = self._char_row(r)
        if key is None or c - OFF not in ACC_CHAR:
            return
        acc = self.accs[self._pc(key[0]).slots[key[1] - 1]]
        if CharacterDialog(self.repo, acc, ACC_CHAR[c - OFF], self).exec():
            self._after_change()

    def _commit_char(self, aid: int, col: int, text: str) -> None:
        target = inline_target(col)
        QTimer.singleShot(0, lambda: self._save_char(aid, target, text))   # 고치기 칸이 닫힌 뒤에

    def _save_char(self, aid: int, target, text: str) -> None:
        old = self.accs.get(aid)
        q = inline_apply(old, target, text) if old and target else None
        if q is None:
            return
        send = copy.deepcopy(q)          # 서버로 보낼 것 (지금 버전으로)
        q.version = old.version + 1      # 서버가 저장하면 버전이 1 오름 → 연달아 고쳐도 충돌 안 나게 미리 맞춤
        self.accs[aid] = q
        self._redraw()
        self._server("캐릭터 수정", self.repo.save_account, send)

    def _save_flag(self, aid: int, field: str, value: bool) -> None:
        """OTP / 지정PC 바꾸기: 화면은 바로, 서버 저장은 뒤에서."""
        old = self.accs.get(aid)
        q = flag_apply(old, field, value) if old else None
        if q is None:
            return
        send = copy.deepcopy(q)
        q.version = old.version + 1
        self.accs[aid] = q
        self._redraw()
        self._server("계정 수정", self.repo.save_account, send)

    # ---- 용도(게임)
    def _use_menu(self, pc_id: int, slot: int):
        acc = self.accs[self._pc(pc_id).slots[slot - 1]]
        return usage_menu(self, acc, [x for x in acc.locations if (x.pc_id, x.slot) == (pc_id, slot)],
                          lambda loc, g: self._set_use(pc_id, slot, acc.id, g))

    def _set_use(self, pc_id: int, slot: int, aid: int, game: str) -> None:
        pc = self._pc(pc_id)
        if pc is None or slot > len(pc.slots) or pc.slots[slot - 1] != aid or pc.uses[slot - 1] == game:
            return
        if not confirm_banned_game(self, self.accs.get(aid), game):
            return
        old, pc.uses[slot - 1] = pc.uses[slot - 1], game
        self._sync_locations(aid)
        self._redraw()
        self._server("용도 바꾸기", self.repo.set_slot_game, pc_id, slot, aid, old, game)

    def _slot_banned(self, pc: PC, slot: int) -> bool:
        """그 자리의 용도(게임)가 그 계정에서 정지 중인가 → 용도를 바꿔야 함."""
        aid = pc.slots[slot - 1] if slot <= len(pc.slots) else None
        g = pc.uses[slot - 1] if slot <= len(pc.uses) else ""
        a = self.accs.get(aid) if aid else None
        return bool(a and g and a.ban(g).active())

    def _ban_use_slots(self) -> list[tuple[int, int]]:
        return [(pc.id, i) for pc in sorted(self.pcs, key=lambda p: p.no)
                for i in range(1, len(pc.slots) + 1) if self._slot_banned(pc, i)]

    def _show_ban_uses(self) -> None:
        """배너를 누르면: 정지된 게임 용도 자리가 있는 컴퓨터만 보고, 첫 자리를 고른다."""
        bad = self._ban_use_slots()
        if not bad:
            return
        self.search.clear()
        self.filter.setCurrentIndex(BAN_USE_MODE)
        pc_id, slot = bad[0]
        row = self._row_of(pc_id, slot)
        if row >= 0:
            self.select_slot(pc_id, slot)
            self.table.scrollTo(self.table.model().index(row, next(
                c for c in range(self.table.columnCount()) if not self.table.isColumnHidden(c))))

    def _row_of(self, pc_id: int, slot: int) -> int:
        return next((i for i, x in enumerate(self._row_map) if x == (pc_id, slot)), -1)

    def _apply_selection(self, cur_col: int | None = None) -> None:
        """선택 표시: 컴퓨터 정보 칸 하나, 또는 고른 자리 줄의 자리+계정 칸."""
        t = self.table
        hpos, vpos = t.horizontalScrollBar().value(), t.verticalScrollBar().value()
        sm = t.selectionModel()
        sm.clearSelection()
        model = t.model()
        if self.selected_cell:
            row = self._row_of(self.selected_cell[0], 1)
            if row >= 0:
                idx = model.index(row, self.selected_cell[1])
                sm.select(idx, QItemSelectionModel.Select)
                sm.setCurrentIndex(idx, QItemSelectionModel.NoUpdate)
        elif self.selected:
            row = self._row_of(*self.selected)
            if row >= 0:
                left, right = model.index(row, OFF - 1), model.index(row, OFF + len(ACCOUNT_COLUMNS) - 1)
                sm.select(QItemSelection(left, right), QItemSelectionModel.Select)
                col = cur_col if cur_col is not None and OFF - 1 <= cur_col < len(all_headers()) else OFF
                sm.setCurrentIndex(model.index(row, col), QItemSelectionModel.NoUpdate)
        # 선택만 바꾸고 보던 위치는 그대로 (자동 스크롤로 첫 열이 가려지지 않게)
        t.horizontalScrollBar().setValue(hpos)
        t.verticalScrollBar().setValue(vpos)
        t.viewport().update()

    def _update_active_block(self) -> None:
        pc_id = self.selected[0] if self.selected else (self.selected_cell[0] if self.selected_cell else None)
        t = self.table
        t.active_block = next(((a, b) for a, b in t.blocks
                               if pc_id is not None and self._row_map[a] and self._row_map[a][0] == pc_id), None)
        t.viewport().update()

    def select_pc_cell(self, pc_id: int, col: int) -> None:
        """컴퓨터 정보 칸 하나만 선택 (복사/바로 수정용). 오른쪽 패널에는 그 컴퓨터 도구를 보여준다."""
        self.selected = None
        self.selected_cell = (pc_id, col)
        self._update_active_block()
        self._apply_selection()
        self._render_panel()

    # ---- LD클라우드 칸
    def _can_pick_cloud(self) -> bool:
        me = self.repo.me
        return hasattr(self.repo, "set_agent_settings") and bool(me.is_admin or me.can("can_control_pc"))

    def _cloud(self, pc: PC) -> tuple[str, str, str]:
        """(보일 이름, 글자색 이름 ('' = 보통), 설명). 이름은 LD에서 바뀐 지금 이름으로."""
        ag = self.agents.get(pc.id)
        now = now_cloud(((ag.state or {}).get("cfg") or {}).get("cloud") if ag else "", self.cloud_names)
        want = now_cloud((pc.agent_settings or {}).get("cloud"), self.cloud_names)
        how = "\n더블클릭해서 바꾸기" if self._can_pick_cloud() else ""
        short = (lambda x: x.rpartition(" #")[0] or x)
        if ag and now:
            tip = f"이 컴퓨터의 실행기가 여는 클라우드 ({self._net(pc)[2]})"
            if want and cloud_id(want) != cloud_id(now):
                tip += f"\n'{short(want)}'(으)로 바꾸는 중이에요 (실행기가 켜져 있으면 곧 바뀜)"
            if ag.online and cloud_id(now) and self.live_ids and cloud_id(now) not in self.live_ids:
                return f"{WARN} {short(now)}", "danger", ("LD CLOUD 목록에 없는 클라우드예요 (지웠거나 기간이 끝났을 수 있음).\n"
                                                          "다른 클라우드로 바꿔 주세요.\n\n") + tip + how
            return short(now), "", tip + how
        if want:
            return short(want), "muted", "정해 두기만 한 클라우드예요 (연결된 실행기가 없음)" + how
        return pc.ld_cloud, "muted", "연결된 실행기가 없어요" + how

    def _pick_cloud(self, pc_id: int) -> None:
        """이 컴퓨터가 열 LD 클라우드를 목록에서 고른다 (PC 조종의 [클라우드 지정]와 같은 값)."""
        pc = self._pc(pc_id)
        devs = live_devices(self.agent_list, self.cloud_names)
        if pc is None:
            return
        if not devs:
            QMessageBox.information(self, "LD클라우드", "아직 LD 클라우드 목록이 없어요. 실행기가 하나라도 켜지면 목록이 올라와요.")
            return
        used = {}
        for p in self.pcs:
            ag = self.agents.get(p.id)
            for c in ((p.agent_settings or {}).get("cloud"), ((ag.state or {}).get("cfg") or {}).get("cloud") if ag else ""):
                if p.id != pc.id and cloud_id(c):
                    used[cloud_id(c)] = p
        ag = self.agents.get(pc.id)
        cur = cloud_id((pc.agent_settings or {}).get("cloud")
                       or (((ag.state or {}).get("cfg") or {}).get("cloud") if ag else ""))
        labels = [d + (f"   ← {used[cloud_id(d)].no}번 컴퓨터" if cloud_id(d) in used else "") for d in devs]
        at = next((i for i, d in enumerate(devs) if cur and cloud_id(d) == cur), 0)
        text, ok = QInputDialog.getItem(self, "LD클라우드 정하기", f"{pc.no}번 컴퓨터가 열 클라우드를 고르세요.\n"
                                        "실행기에 바로 전달되고, 다음에 [시작]하거나 로그인할 때부터 그 클라우드를 열어요.", labels, at, False)
        if not ok or text not in labels:
            return
        new = devs[labels.index(text)]
        if cloud_id(new) in used:
            p = used[cloud_id(new)]
            QMessageBox.warning(self, "같은 클라우드", f"{new.split(' #')[0]} 은(는) {p.no}번 컴퓨터가 쓰고 있어요.\n"
                                "한 클라우드는 한 컴퓨터에만 정할 수 있어요. 그 컴퓨터를 먼저 다른 클라우드로 바꿔 주세요.")
            return
        if cloud_id(new) == cur:
            return
        s = dict(pc.agent_settings or {})
        s["cloud"] = new
        pc.agent_settings = s
        self._redraw()
        self._server("LD클라우드 정하기", self.repo.set_agent_settings, pc.id, s)

    def _can_edit_pc(self) -> bool:
        return self.repo.me.can("can_edit_pc")

    def _cell_double_clicked(self, r: int, c: int) -> None:
        if r >= len(self._row_map) or not self._row_map[r]:
            return
        if c in EDIT_COLS and self._can_edit_pc():
            return  # 칸 안에서 바로 수정 (편집창이 열림)
        if c == CLOUD_COL and self._can_pick_cloud():
            self._pick_cloud(self._row_map[r][0])
            return
        self.open_slot(*self._row_map[r])

    def _commit_pc_cell(self, row: int, col: int, text: str) -> None:
        """바로 수정/붙여넣기 결과를 저장한다. 표를 다시 그리므로 편집이 끝난 뒤에 실행한다."""
        if col not in EDIT_COLS or row >= len(self._row_map) or not self._row_map[row]:
            return
        pc_id, field = self._row_map[row][0], EDIT_COLS[col]
        QTimer.singleShot(0, lambda: self._save_pc_field(pc_id, field, text))

    def _save_pc_field(self, pc_id: int, field: str, value: str) -> None:
        pc = self._pc(pc_id)
        value = value.strip() if field != "anydesk_pw" else value
        if not pc or getattr(pc, field) == value:
            return
        q = copy.deepcopy(pc)
        setattr(q, field, value)
        if run_safely(self, self.repo.save_pc, q):
            self._after_change()
        else:
            self.reload_later()

    def eventFilter(self, obj, ev) -> bool:
        if obj is self.table and ev.type() == QEvent.KeyPress:
            idx = self.table.currentIndex()
            if not idx.isValid():
                return False
            if ev.matches(QKeySequence.Copy):
                real = idx.data(REAL_ROLE)
                copy_text(real if real is not None else (idx.data() or ""))
                return True
            if ev.matches(QKeySequence.Paste):
                if idx.column() in EDIT_COLS and self._can_edit_pc():
                    text = (QApplication.clipboard().text() or "").splitlines()
                    self._commit_pc_cell(idx.row(), idx.column(), text[0] if text else "")
                return True
        return False

    # ---------------------------------------------------------------- 패널
    def _clear_panel(self) -> None:
        def clear(layout):
            while layout.count():
                item = layout.takeAt(0)
                w = item.widget()
                if w:
                    w.setParent(None)
                    w.deleteLater()
                elif item.layout():
                    clear(item.layout())
        clear(self.panel_lay)
        clear(self.foot_lay)

    def _render_panel(self) -> None:
        bar = self.panel_scroll.verticalScrollBar()
        key = (self.selected, self.selected_cell)
        keep = bar.value() if key == self._panel_key else 0     # 다른 자리를 고르면 맨 위부터
        self._panel_key = key
        self._fill_panel()
        self.panel_foot.setVisible(self.foot_lay.count() > 0)
        QTimer.singleShot(0, lambda: bar.setValue(keep))

    def _fill_panel(self) -> None:
        self._clear_panel()
        L = self.panel_lay
        if not self.selected and self.selected_cell and self._pc(self.selected_cell[0]):
            pc = self._pc(self.selected_cell[0])
            self.panel_title.setText(f"{pc.no}번 컴퓨터")
            self.panel_sub.setText(pc.name)
            self._pc_tools(pc)
            self._net_fields(pc)
            t = QLabel("· 칸을 더블클릭하면 바로 수정돼요.\n· Ctrl+C로 복사, Ctrl+V로 붙여넣기 할 수 있어요.\n"
                       "· 자리 줄을 누르면 그 자리의 계정 정보가 나와요.")
            t.setObjectName("help")
            t.setWordWrap(True)
            L.addWidget(t)
            L.addStretch(1)
            return
        if not self.selected:
            self.panel_title.setText("자리를 선택하세요")
            self.panel_sub.setText("왼쪽 목록에서 자리를 누르세요.")
            for line in ("· 빈 자리를 누르면 넣을 수 있는 계정만 보여요.",
                         "· 계정이 든 자리를 누르면 정보와 빼기/옮기기가 나와요.",
                         "· 같은 컴퓨터의 자리끼리는 [자리 바꾸기]로 서로 바꿀 수 있어요.",
                         "· 용도 칸을 누르면 그 자리에서 쓸 게임을 바꿀 수 있어요.",
                         "· 같은 계정도 용도가 다르면 같은 컴퓨터의 다른 자리에 또 넣을 수 있어요.",
                         "· 자리를 두 번 누르면 계정 수정 창이 열려요."):
                t = QLabel(line)
                t.setWordWrap(True)
                t.setObjectName("help")
                L.addWidget(t)
            L.addStretch(1)
            return
        pc = self._pc(self.selected[0])
        slot = self.selected[1]
        aid = pc.slots[slot - 1] if pc and slot <= len(pc.slots) else None
        self.panel_title.setText(f"{pc.no}번 컴퓨터 · {slot}자리")
        self._pc_tools(pc, slot)
        if aid and aid in self.accs:
            self.panel_sub.setText(pc.name)
            self._render_occupied(self.accs[aid], pc, slot)
        elif aid:
            self.panel_sub.setText("다른 담당자의 계정이 들어 있어요.")
            t = QLabel("이 자리의 계정 정보는 볼 수 없어요. 빼거나 바꾸려면 관리자에게 요청하세요.")
            t.setWordWrap(True)
            L.addWidget(t)
            L.addStretch(1)
        else:
            self.panel_sub.setText("빈 자리예요. 이 자리에서 쓸 용도와 넣을 계정을 고르세요.")
            self._render_picker()

    def swap_numbers(self, pc: PC) -> None:
        """이 컴퓨터와 다른 컴퓨터의 번호를 서로 바꾼다 (블록이 통째로 자리를 바꿈)."""
        others = [p for p in self.pcs if p.id != pc.id]
        if not others:
            return
        items = [f"{p.no}. {p.name}" for p in others]
        choice, ok = QInputDialog.getItem(self, "번호 바꾸기",
                                          f"[{pc.no}. {pc.name}]과(와) 번호를 서로 바꿀 컴퓨터를 고르세요.\n"
                                          "컴퓨터 정보, 자리 계정, 실행기 연결은 각 컴퓨터에 그대로 붙어서 같이 움직여요.",
                                          items, 0, False)
        if not ok:
            return
        other = others[items.index(choice)]
        if QMessageBox.question(self, "번호 바꾸기",
                                f"{pc.no}번 ↔ {other.no}번\n\n"
                                f"이제 {pc.no}번 = {other.name}, {other.no}번 = {pc.name} 이 돼요. 바꿀까요?") != QMessageBox.Yes:
            return
        if run_safely(self, self.repo.swap_pc_numbers, pc.id, other.id):
            self._after_change()

    def _swap_pairs(self, pc: PC, slot: int | None) -> list[tuple[int, int]]:
        """서로 바꿀 수 있는 두 자리들. slot을 고른 상태면 그 자리가 들어간 것만.
        둘 다 빈 자리이거나, 볼 수 없는 계정이 든 자리는 뺀다."""
        ok = [i for i, aid in enumerate(pc.slots, start=1) if aid is None or aid in self.accs]
        return [(i, j) for i in ok for j in ok
                if i < j and slot in (None, i, j) and (pc.slots[i - 1] or pc.slots[j - 1])]

    def _swap_button(self, pc: PC, slot: int | None):
        """자리 서로 바꾸기: 하나뿐이면 바로 바꾸는 버튼, 여러 개면 고르는 버튼. 바꿀 게 없으면 None."""
        pairs = self._swap_pairs(pc, slot)
        if not pairs:
            return None
        tip = "두 자리의 계정을 서로 바꿔요 (용도도 같이). 한 번 더 누르면 원래대로 돌아와요.\n" \
              "1자리 = A 로그인, 2자리 = B 로그인이라서 실행기의 A/B 로그인 계정도 같이 바뀌어요."
        if len(pairs) == 1:
            a, b = pairs[0]
            return button(f"{a}자리 ↔ {b}자리 바꾸기", "", lambda: self.swap_slots(pc.id, a, b), tip)

        def who(i: int) -> str:
            acc = self.accs.get(pc.slots[i - 1])
            return f"{acc.owner or '(명의자 없음)'} · {acc.login_id}".replace("&", "&&") if acc else "빈 자리"

        b = button(f"{slot}자리를 다른 자리와 바꾸기" if slot else "자리 서로 바꾸기", "", None, tip)
        m = QMenu(b)
        for i, j in pairs:
            other = j if i == slot else i
            m.addAction(f"{other}자리와 바꾸기  ({who(other)})" if slot else f"{i}자리 ↔ {j}자리",
                        lambda _=False, i=i, j=j: self.swap_slots(pc.id, i, j))   # _ = 메뉴가 넘기는 체크 여부
        b.setMenu(m)
        return b

    def _pc_tools(self, pc: PC, slot: int | None = None) -> None:
        """패널 맨 위: 이 컴퓨터 수정, 자리 추가/삭제, 자리 서로 바꾸기."""
        can_edit = self.repo.me.can("can_edit_pc")
        row = FlowLayout(spacing=6)   # 패널이 좁아서 버튼이 많으면 다음 줄로 (글자가 잘리지 않게)
        row.addWidget(button("컴퓨터 수정" if can_edit else "컴퓨터 정보", "", lambda: self.edit_pc(pc)))
        if can_edit:
            row.addWidget(button("번호 바꾸기", "", lambda: self.swap_numbers(pc),
                                 "다른 컴퓨터와 번호를 서로 바꿔요 (계정·정보·실행기는 각 컴퓨터에 그대로 붙어서 함께 옮겨져요)"))
            row.addWidget(button("+ 자리", "", lambda: self.change_slots(pc, +1), "이 컴퓨터에 계정 자리를 하나 더 만들어요"))
            if pc.slot_count > MIN_SLOTS:
                if slot and slot <= len(pc.slots) and pc.slots[slot - 1] is None:
                    row.addWidget(button(f"- {slot}자리", "", lambda: self.change_slots(pc, -1, slot),
                                         "이 빈 자리를 없애요. 아래 자리 계정은 한 칸씩 위로 올라와요"))
                else:
                    row.addWidget(button("- 자리", "", lambda: self.change_slots(pc, -1),
                                         "맨 아래 빈 자리를 없애요. 그 아래 자리 계정은 한 칸씩 위로 올라와요"))
        self.panel_lay.addLayout(row)
        swap = self._swap_button(pc, slot)
        if swap:
            self.panel_lay.addWidget(swap)
        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet(f"background:{T('line')};")
        self.panel_lay.addWidget(line)

    def _net(self, pc: PC) -> tuple[str, str, str]:
        """(MAC, 공인 IP, 언제 기준) — 연결된 실행기가 알려 준 값. 실행기가 없으면 고정된 MAC만."""
        ag = self.agents.get(pc.id)
        if ag is None:
            return pc.mac, "", ""
        sec = ag.seconds_ago
        if ag.online:
            when = "실행기 켜짐"
        elif sec is None:
            when = "실행기 꺼짐"
        else:
            m = int(sec // 60)
            when = "실행기 꺼짐 · " + (f"{m // 1440}일 전" if m >= 1440 else f"{m // 60}시간 전" if m >= 60 else f"{max(m, 1)}분 전")
        return ag.mac or pc.mac, ag.public_ip, when

    def _net_tip(self, pc: PC) -> str:
        mac, ip, when = self._net(pc)
        return (f"{pc.no}번 컴퓨터  {pc.name}".rstrip()
                + f"\nMAC: {mac or '(모름)'}\n공인 IP: {ip or '(모름)'}"
                + (f"\n({when} 기준)" if when else "\n(연결된 실행기가 없어요)")
                + "\n\n눌러서 컴퓨터 정보 보기")

    def _net_fields(self, pc: PC) -> None:
        """컴퓨터 칸을 골랐을 때 패널: 실행기가 알려 준 MAC·공인 IP (복사 단추)."""
        mac, ip, when = self._net(pc)
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        self._field(grid, 0, "MAC", mac, mac or None)
        self._field(grid, 1, "공인 IP", ip, ip or None)
        grid.setColumnStretch(1, 1)
        self.panel_lay.addLayout(grid)
        note = muted(f"실행기가 알려 준 값이에요 ({when})." if when else "연결된 실행기가 없어서 공인 IP는 몰라요.")
        note.setWordWrap(True)
        self.panel_lay.addWidget(note)

    def _field(self, grid: QGridLayout, row: int, name: str, value: str, copy: str | None = None) -> None:
        k = muted(name)
        k.setFixedWidth(px(72))
        v = QLabel(value or "-")
        v.setWordWrap(True)
        v.setTextInteractionFlags(Qt.TextSelectableByMouse)
        grid.addWidget(k, row, 0, Qt.AlignTop)
        grid.addWidget(v, row, 1)
        if copy is not None:
            grid.addWidget(button("복사", "ghost", lambda: copy_text(copy), "클립보드에 복사"), row, 2, Qt.AlignTop)

    def _render_occupied(self, a: Account, pc: PC, slot: int) -> None:
        L = self.panel_lay
        top = QHBoxLayout()
        top.addWidget(label(a.owner or "(명의자 없음)", "title"))
        top.addWidget(badge(a.provider, "info"))
        top.addStretch(1)
        L.addLayout(top)
        L.addWidget(muted("이 자리의 용도"))
        taken = {x.game: f"{x.slot}자리에서 쓰고 있어요" for x in a.locations if (x.pc_id, x.slot) != (pc.id, slot)}
        banned = {g: a.ban_note(g) for g in GAMES if a.ban(g).active()}
        L.addWidget(use_chips(pc.uses[slot - 1], lambda g: self._set_use(pc.id, slot, a.id, g), taken, banned))
        cur = pc.uses[slot - 1]
        if cur in banned:
            warn = QLabel(f"<b>{WARN} 이 계정은 {html.escape(banned[cur])}이에요.</b><br>"
                          "이 자리의 게임 종류(용도)를 위에서 다른 게임으로 바꿔 주세요.")
            warn.setTextFormat(Qt.RichText)
            warn.setWordWrap(True)
            warn.setStyleSheet(f"color:{T('danger')}; background:{T('danger_soft')}; border:1px solid {T('danger_line')};"
                               f" border-radius:{px(8)}px; padding:{px(8)}px {px(10)}px;")
            L.addWidget(warn)
        I = QVBoxLayout()
        I.setSpacing(px(10))
        bans = a.ban_labels()
        if bans:
            chips = QWidget()
            br = FlowLayout(chips, spacing=px(6))
            for lab in bans:
                br.addWidget(badge(lab, "ban"))
            I.addWidget(chips)
        others = [x for x in a.locations if (x.pc_id, x.slot) != (pc.id, slot)]
        if others:
            t = muted("이 계정이 있는 다른 자리: " + ", ".join(f"{x.slot}자리({x.game or NO_USE})" for x in others))
            t.setWordWrap(True)
            I.addWidget(t)
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        rows = [("아이디", a.login_id, a.login_id), ("비밀번호", "●" * 8 if a.password else "", a.password),
                ("연락처", format_phone(a.contact), None), ("메월코드", a.tag, None),
                ("보안", " · ".join(x for x, on in (("OTP 있음", a.has_otp), ("지정PC", a.fixed_pc)) if on) or "없음", None),
                ] + [(g, a.char_summary(g), None) for g in GAMES]
        if a.note:
            rows.append(("비고", a.note, None))
        for i, (k, v, c) in enumerate(rows):
            self._field(grid, i, k, v, c)
        grid.setColumnStretch(1, 1)
        I.addLayout(grid)
        L.addLayout(I)
        L.addStretch(1)
        F = self.foot_lay
        can_edit = self.repo.me.can("can_edit_account")
        main = QHBoxLayout()
        main.addWidget(button("계정 수정" if can_edit else "계정 정보 보기", "primary" if can_edit else "",
                              lambda: self.open_slot(*self.selected)), 1)
        main.addWidget(button("자리에서 빼기", "danger", lambda: self._unassign(a, pc.id, slot)), 1)
        F.addLayout(main)
        acts = QHBoxLayout()
        acts.addWidget(button("다른 자리로 옮기기", "", lambda: self._move(a, pc.id, slot)), 1)
        acts.addWidget(button("다른 자리로 복사", "", lambda: self._copy(a, pc.id, slot),
                              "이 계정을 이 컴퓨터의 빈 자리에 다른 용도(게임)로 하나 더 넣어요. 지금 자리는 그대로예요."), 1)
        F.addLayout(acts)

    def _render_picker(self) -> None:
        L = self.panel_lay
        if self.pick_game not in GAMES:
            self.pick_game = ""
        L.addWidget(use_chips(self.pick_game, self._choose_game))
        self.pick_search = QLineEdit()
        self.pick_search.setPlaceholderText("명의자, 아이디, 닉네임으로 찾기")
        self.pick_search.setClearButtonEnabled(True)
        L.addWidget(self.pick_search)
        fl = QHBoxLayout()
        self.pick_provider = QComboBox()
        self.pick_provider.addItems(["모든 유형"] + list(PROVIDERS))
        self.pick_ban = QComboBox()
        self.pick_ban.addItems(["정지 계정 포함", "정지 없는 계정만"] + [f"{g} 가능한 계정" for g in GAMES])
        fl.addWidget(self.pick_provider, 1)
        fl.addWidget(self.pick_ban, 1)
        L.addLayout(fl)
        self.pick_show_blocked = QCheckBox("명의자 규칙 때문에 못 넣는 계정도 보기")
        L.addWidget(self.pick_show_blocked)
        self.pick_count = muted()
        self.pick_count.setWordWrap(True)
        L.addWidget(self.pick_count)
        self.pick_list = QListWidget()
        self.pick_list.setObjectName("pickList")
        self.pick_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.pick_list.setWordWrap(True)
        self.pick_list.itemDoubleClicked.connect(lambda _: self._assign_selected())
        self.pick_list.setMinimumHeight(px(200))     # 창이 작아도 계정이 몇 개는 보이게
        L.addWidget(self.pick_list, 1)
        self.pick_btn = button(f"이 자리에 {self.pick_game} 용도로 넣기" if self.pick_game else "용도를 먼저 고르세요",
                               "primary", self._assign_selected)
        self.foot_lay.addWidget(self.pick_btn)
        self.pick_search.textChanged.connect(self._fill_picker)
        self.pick_provider.currentTextChanged.connect(self._fill_picker)
        self.pick_ban.currentTextChanged.connect(self._fill_picker)
        self.pick_show_blocked.toggled.connect(self._fill_picker)
        self._fill_picker()

    def _choose_game(self, game: str) -> None:
        """넣을 용도 고르기: 검색어와 필터는 그대로 두고 패널만 다시 그린다."""
        keep = (self.pick_search.text(), self.pick_provider.currentIndex(), self.pick_ban.currentIndex(),
                self.pick_show_blocked.isChecked())
        self.pick_game = game
        self._render_panel()
        self.pick_search.setText(keep[0])
        self.pick_provider.setCurrentIndex(keep[1])
        self.pick_ban.setCurrentIndex(keep[2])
        self.pick_show_blocked.setChecked(keep[3])

    def _fill_picker(self) -> None:
        self.pick_list.clear()
        q = self.pick_search.text().strip().lower()
        prov = self.pick_provider.currentText()
        ban_mode = self.pick_ban.currentIndex()
        show_blocked = self.pick_show_blocked.isChecked()
        all_accs = list(self.accs.values())
        target_pc = self.selected[0] if self.selected else None
        n = blocked = 0
        game = self.pick_game
        # 이 컴퓨터에 이미 있는 계정(다른 용도로 한 번 더 넣기)을 먼저, 그다음 명의자순
        for a in sorted(all_accs, key=lambda x: (not x.locations, x.owner, x.login_id)):
            if not a.usable:
                continue
            here = [x for x in a.locations if x.pc_id == target_pc]
            if a.locations and (not game or not here or game in a.uses):
                continue   # 다른 컴퓨터에 있거나, 이미 이 용도로 쓰는 계정
            if prov != "모든 유형" and a.provider != prov:
                continue
            if q and q not in a.search_text():
                continue
            if ban_mode == 1 and a.ban_labels():
                continue
            if ban_mode >= 2 and a.ban(GAMES[ban_mode - 2]).active():
                continue
            why = place_violation(a, game, target_pc, all_accs) if target_pc else None
            if why and not here:
                blocked += 1
                if not show_blocked:
                    continue
            # 보여줄 게임 줄: '메랜 가능' 필터면 메랜만, '플래닛 가능'이면 플래닛만, 그 외에는 둘 다
            games = [GAMES[ban_mode - 2]] if ban_mode >= 2 else list(GAMES)
            it = QListWidgetItem()
            it.setData(Qt.UserRole, a.id)
            card = self._pick_card(a, games, why, here)
            if why:
                it.setFlags(Qt.NoItemFlags)  # 고를 수 없게
                it.setToolTip(why)
            else:
                n += 1
            # 화면에 붙기 전이라 자동 크기가 작게 나오므로 줄 수로 높이를 직접 정한다
            f = QFont(self.font())
            f.setPixelSize(px(14))
            lines = 1 + len(games) + (2 if why else 0) + (1 if here else 0)
            it.setSizeHint(QSize(0, lines * QFontMetrics(f).lineSpacing() + (lines - 1) * px(2) + px(24)))
            self.pick_list.addItem(it)
            self.pick_list.setItemWidget(it, card)
        msg = f"넣을 수 있는 계정 {n}개"
        if blocked:
            msg += f"  ·  명의자 규칙으로 제외 {blocked}개"
        self.pick_count.setText(msg)
        self.pick_count.setToolTip("탈퇴하지 않았고, 명의자 규칙(같은 명의 최대 2개 · 같은 컴퓨터에만)에 맞는 계정\n"
                                   "이미 이 컴퓨터에 있는 계정은 다른 용도를 고르면 맨 위에 나와요")
        if self.pick_list.count() == 0:
            it = QListWidgetItem("조건에 맞는 계정이 없어요")
            it.setFlags(Qt.NoItemFlags)
            self.pick_list.addItem(it)

    def _pick_card(self, a: Account, games: list[str], why: str | None, here: list[Location] = ()) -> QWidget:
        """오른쪽 목록 한 칸. here: 이 컴퓨터에서 이미 들어 있는 자리 (다른 용도로 한 번 더 넣는 경우)
        1줄: 명의자 [유형] 아이디
        2~3줄: ● 메랜: 대표캐릭터 / ● 플래닛: 대표캐릭터  (초록 = 그 게임에 쓸 수 있음, 빨강 = 정지)
        """
        faint = T("faint")
        ink = faint if why else T("ink")
        sub = faint if why else T("muted")
        w = QWidget()
        w.setAttribute(Qt.WA_TransparentForMouseEvents)  # 클릭은 목록 칸이 받는다
        lay = QVBoxLayout(w)
        lay.setContentsMargins(px(2), px(2), px(2), px(2))
        lay.setSpacing(px(2))

        def rich(text: str) -> QLabel:
            lab = QLabel(text)
            lab.setTextFormat(Qt.RichText)
            lab.setStyleSheet("background: transparent;")
            return lab

        owner = html.escape(a.owner or format_phone(a.contact) or "(명의자 없음)")
        lay.addWidget(rich(f"<span style='color:{ink}; font-weight:bold'>{owner}</span>&nbsp;&nbsp;"
                           f"<span style='color:{sub}'>[{html.escape(a.provider)}]</span>&nbsp;"
                           f"<span style='color:{ink}'>{html.escape(a.login_id)}</span>"))
        if here:
            uses = ", ".join(f"<span style='color:{game_colors(x.game)[0] if x.game else sub}; font-weight:bold'>"
                             f"{x.slot}자리 {html.escape(x.game or NO_USE)}</span>" for x in here)
            lay.addWidget(rich(f"<span style='color:{sub}'>이 컴퓨터에서 사용 중:</span> {uses}"))
        for g in games:
            banned = a.ban(g).active()
            dot = faint if why else (T("danger") if banned else T("success"))
            m = a.main(g)
            more = len(a.chars(g)) - 1
            text = (m.text() + (f" 외 {more}" if more > 0 else "")) if m else "캐릭터 없음"
            lay.addWidget(rich(f"<span style='color:{dot}; font-size:{px(14)}px'>●</span>&nbsp;"
                               f"<span style='color:{sub}'>{g}:</span>&nbsp;"
                               f"<span style='color:{ink}'>{html.escape(text)}</span>"))
        if why:
            reason = rich(f"<span style='color:{T('danger')}'>넣을 수 없음: {html.escape(why)}</span>")
            reason.setWordWrap(True)
            lay.addWidget(reason)
        return w

    # ---------------------------------------------------------------- 동작
    def select_slot(self, pc_id: int, slot: int, col: int | None = None) -> None:
        self.selected = (pc_id, slot)
        self.selected_cell = None
        self._update_active_block()
        self._apply_selection(col)
        self._render_panel()

    def open_slot(self, pc_id: int, slot: int) -> None:
        pc = self._pc(pc_id)
        aid = pc.slots[slot - 1] if pc else None
        if aid and aid in self.accs:
            if AccountDialog(self.repo, self.accs[aid], self).exec():
                self._after_change()
        else:
            self.select_slot(pc_id, slot)

    def _assign_selected(self) -> None:
        it = self.pick_list.currentItem()
        aid = it.data(Qt.UserRole) if it else None
        if not aid or not self.selected:
            QMessageBox.information(self, "계정 선택", "넣을 계정을 목록에서 고르세요.")
            return
        game = self.pick_game
        if not game:
            QMessageBox.information(self, "용도 고르기", "이 자리에서 쓸 용도(게임)를 먼저 고르세요.")
            return
        if not confirm_banned_game(self, self.accs.get(aid), game):
            return
        pc_id, slot = self.selected
        self._put_local(pc_id, slot, aid, game)
        self._redraw()
        self._server("계정 넣기", self.repo.assign, pc_id, slot, aid, game)

    def _at(self, a: Account, pc_id: int, slot: int) -> Location | None:
        return next((x for x in a.locations if (x.pc_id, x.slot) == (pc_id, slot)), None)

    def _unassign(self, a: Account, pc_id: int, slot: int) -> None:
        here = self._at(a, pc_id, slot)
        if here is None:
            return
        rest = [x for x in a.locations if x is not here]
        after = ("다른 자리는 그대로예요: " + ", ".join(f"{x.slot}자리({x.game or NO_USE})" for x in rest)) if rest \
            else "계정은 '사용가능'으로 돌아가요."
        if QMessageBox.question(self, "자리에서 빼기",
                                f"{here.text()}에서 {a.login_id} 계정을 뺄까요?\n{after}") == QMessageBox.Yes:
            self._take_local(pc_id, slot)
            self._redraw()
            self._server("자리에서 빼기", self.repo.unassign, pc_id, slot, a.id, here.game)

    def _move(self, a: Account, pc_id: int, slot: int) -> None:
        here = self._at(a, pc_id, slot)
        if here is None:
            return
        only = pc_id if len(a.locations) > 1 else None   # 다른 자리에도 있는 계정은 같은 컴퓨터 안에서만
        empties = [(p, i) for p in self.pcs if only in (None, p.id) for i, x in enumerate(p.slots, start=1) if x is None]
        if not empties:
            QMessageBox.information(self, "옮기기", "이 계정은 이 컴퓨터의 다른 자리에도 있어서 이 컴퓨터 안에서만 옮길 수 있는데,\n"
                                    "이 컴퓨터에 빈 자리가 없어요." if only else "빈 자리가 없어요.")
            return
        labels = [f"{p.no}번 컴퓨터 {i}자리  ({p.name})" for p, i in empties]
        choice, ok = QInputDialog.getItem(self, "다른 자리로 옮기기", f"{a.login_id} 계정을 옮길 자리", labels, 0, False)
        if ok:
            p, i = empties[labels.index(choice)]
            game = here.game
            self._take_local(pc_id, slot)
            self._put_local(p.id, i, a.id, game)
            self.selected = (p.id, i)
            self._redraw()
            self._server("다른 자리로 옮기기", self.repo.move, a.id, p.id, i, pc_id, slot)

    def _copy(self, a: Account, pc_id: int, slot: int) -> None:
        """같은 계정을 같은 컴퓨터의 빈 자리에 다른 용도로 하나 더 넣기 (지금 자리는 그대로)."""
        here = self._at(a, pc_id, slot)
        pc = self._pc(pc_id)
        if here is None or pc is None:
            return
        if not here.game:
            QMessageBox.information(self, "복사", f"먼저 {slot}자리의 용도(게임)를 정해 주세요.\n"
                                    "같은 계정은 용도가 서로 달라야 다른 자리에 또 넣을 수 있어요.")
            return
        empties = [i for i, x in enumerate(pc.slots, start=1) if x is None]
        if not empties:
            QMessageBox.information(self, "복사", "같은 계정은 한 컴퓨터 안에서만 복사할 수 있는데,\n"
                                    "이 컴퓨터에 빈 자리가 없어요. 자리를 먼저 늘려 주세요.")
            return
        used = {x.game for x in a.locations}
        games = [g for g in GAMES if g not in used]
        if not games:
            QMessageBox.information(self, "복사", "이 계정은 이미 모든 용도(" + ", ".join(GAMES) + ")로 들어가 있어요.")
            return
        labels = [f"{pc.no}번 컴퓨터 {i}자리" for i in empties]
        choice, ok = QInputDialog.getItem(self, "다른 자리로 복사", f"{a.login_id} 계정을 하나 더 넣을 자리", labels, 0, False)
        if not ok:
            return
        target = empties[labels.index(choice)]
        glabels = [g + (f"   {WARN} {a.ban_note(g)}" if a.ban(g).active() else "") for g in games]
        first = next((k for k, g in enumerate(games) if not a.ban(g).active()), 0)   # 정지 아닌 게임을 먼저 골라 둠
        pick, ok = QInputDialog.getItem(self, "다른 자리로 복사", f"{target}자리에서 쓸 용도(게임)", glabels, first, False)
        if not ok:
            return
        game = games[glabels.index(pick)]
        if not confirm_banned_game(self, a, game):
            return
        why = place_violation(a, game, pc_id, list(self.accs.values()))
        if why:
            QMessageBox.information(self, "복사", why)
            return
        self._put_local(pc_id, target, a.id, game)
        self.selected = (pc_id, target)
        self._redraw()
        self._server("다른 자리로 복사", self.repo.assign, pc_id, target, a.id, game)

    def swap_slots(self, pc_id: int, a: int, b: int) -> None:
        """한 컴퓨터 안에서 두 자리를 서로 바꾼다. 고른 자리에 계정이 있었으면 그 계정을 따라 선택도 옮긴다."""
        pc = self._pc(pc_id)
        if pc is None or max(a, b) > len(pc.slots):
            return
        acc_a, acc_b = pc.slots[a - 1], pc.slots[b - 1]
        game_a, game_b = pc.uses[a - 1], pc.uses[b - 1]
        if acc_a is None and acc_b is None:
            return
        self._swap_local(pc, a, b)
        if self.selected == (pc_id, a) and acc_a:
            self.selected = (pc_id, b)
        elif self.selected == (pc_id, b) and acc_b:
            self.selected = (pc_id, a)
        self._redraw()
        self._server("자리 바꾸기", self.repo.swap_slots, pc_id, a, b, acc_a, acc_b, game_a, game_b)

    def change_slots(self, pc: PC, delta: int, slot: int | None = None) -> None:
        """자리 추가(+1) / 빈 자리 삭제(-1). 최소 MIN_SLOTS개.
        삭제: slot이 빈 자리면 그 자리, 아니면 맨 아래 빈 자리를 없애고
        그 아래 자리 계정(용도 포함)은 한 칸씩 위로 올린다. 예) 1·4자리에 계정, 2자리 삭제 → 4자리 계정이 3자리로."""
        new = pc.slot_count + delta
        if new < MIN_SLOTS:
            return
        q = copy.deepcopy(pc)
        q.slot_count = new
        if delta > 0:
            if run_safely(self, self.repo.save_pc, q):
                self._after_change()
            else:
                self.reload_later()
            return
        empty = [i for i in range(1, len(pc.slots) + 1) if pc.slots[i - 1] is None]
        if not empty:
            QMessageBox.information(self, "자리 삭제",
                                    "빈 자리가 없어요. 없앨 자리의 계정을 먼저 빼거나 옮긴 뒤 삭제하세요.")
            return
        gone = slot if slot in empty else empty[-1]
        # 빈 자리를 맨 아래까지 한 칸씩 내려 보낸다 (= 아래 계정들이 한 칸씩 올라옴). 서버에는 자리 바꾸기로 차례로 저장
        slots, uses = list(pc.slots), list(pc.uses)
        steps = []
        for b in range(gone + 1, len(slots) + 1):
            a = b - 1
            if slots[b - 1] is not None:
                steps.append((a, b, slots[a - 1], slots[b - 1], uses[a - 1], uses[b - 1]))
            slots[a - 1], slots[b - 1] = slots[b - 1], slots[a - 1]
            uses[a - 1], uses[b - 1] = uses[b - 1], uses[a - 1]

        def work():
            for a, b, acc_a, acc_b, game_a, game_b in steps:
                self.repo.swap_slots(pc.id, a, b, acc_a, acc_b, game_a, game_b)
            self.repo.save_pc(q)

        if self.selected and self.selected[0] == pc.id and self.selected[1] >= gone:
            s = self.selected[1]
            self.selected = (pc.id, min(s - 1 if s > gone else s, new))
        if run_safely(self, work):
            self._after_change()
        else:
            self.reload_later()

    def edit_pc(self, pc: PC | None) -> None:
        next_no = max((p.no for p in self.pcs), default=0) + 1
        dlg = PcDialog(self.repo, pc, next_no, self)
        if dlg.exec():
            if dlg.deleted:
                self.selected = None
            self._after_change()
