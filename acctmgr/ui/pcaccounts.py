"""PC 조종 화면: 고른 컴퓨터의 자리별 계정 정보 표 (보기 · 복사 · 더블클릭으로 계정 창)."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QKeySequence
from PySide6.QtWidgets import QAbstractItemView, QTableWidget, QTableWidgetItem

from .common import T, copy_text, px, style_table, zoom_rows
from .dialogs import AccountDialog
from .sheet import ACC_CHAR, ACCOUNT_COLUMNS, CHAR_HELP, SheetNav, cap_widths, fill_account_cells

MAX_ROWS = 4                  # 이보다 자리가 많으면 표 안에서 스크롤
HIDE = {"위치"}               # 고른 컴퓨터라서 다시 보여 줄 필요 없음
HELP = "더블클릭: 계정 창 열기 · Ctrl+C: 이 칸 복사"


class PcAccounts(QTableWidget):
    def __init__(self, repo, on_saved, on_height):
        super().__init__(0, 0)
        self.repo, self.on_saved, self.on_height = repo, on_saved, on_height
        self.pc, self.accs, self.show_pw = None, {}, False
        self._key = None
        self.verticalHeader().setVisible(False)
        style_table(self)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.cellDoubleClicked.connect(self._open)
        self.nav = SheetNav(self, "zoom_pc_accounts", self.redraw)

    def show_pc(self, pc, accs: dict) -> None:
        """몇 초마다 불리므로, 내용이 그대로면 다시 그리지 않는다 (고른 칸·스크롤 유지)."""
        key = (pc.id, tuple(pc.slots), tuple(pc.uses), id(accs), tuple(ACCOUNT_COLUMNS)) if pc else None
        if key == self._key:
            return
        self._key, self.pc, self.accs = key, pc, accs
        self.redraw()

    def set_show_pw(self, on: bool) -> None:
        self.show_pw = on
        self.redraw()

    def _acc(self, r: int):
        """(계정 id, 볼 수 있으면 계정)"""
        aid = self.pc.slots[r] if self.pc and 0 <= r < len(self.pc.slots) else None
        return aid, self.accs.get(aid) if aid else None

    def redraw(self) -> None:
        cur, hpos = (self.currentRow(), self.currentColumn()), self.horizontalScrollBar().value()
        slots = self.pc.slots if self.pc else []
        self.clearSpans()
        self.clearContents()
        self.setColumnCount(1 + len(ACCOUNT_COLUMNS))
        self.setHorizontalHeaderLabels(["자리"] + ACCOUNT_COLUMNS)
        self.setRowCount(len(slots))
        for i, name in enumerate(ACCOUNT_COLUMNS):
            self.setColumnHidden(1 + i, name in HIDE)
        bold = self.nav.bold_font()
        for r in range(len(slots)):
            aid, acc = self._acc(r)
            it = QTableWidgetItem(f"{r + 1}" + {0: " (A)", 1: " (B)"}.get(r, ""))
            it.setTextAlignment(Qt.AlignCenter)
            it.setFont(bold)
            self.setItem(r, 0, it)
            if acc is None:
                it = QTableWidgetItem("볼 수 없는 계정이 들어 있음" if aid else "비어 있음")
                it.setForeground(QColor(T("muted")))
                self.setItem(r, 1, it)
                self.setSpan(r, 1, 1, len(ACCOUNT_COLUMNS))
                continue
            fill_account_cells(self, r, 1, acc, self.show_pw, {}, bold, None, [self.pc.uses[r]])
            for i in range(len(ACCOUNT_COLUMNS)):
                it = self.item(r, 1 + i)
                chars = it.toolTip().replace(CHAR_HELP, "").strip() if i in ACC_CHAR else ""
                it.setToolTip(f"{chars}\n\n{HELP}" if chars else HELP)
        cap_widths(self, 1, self.nav.zoom)
        self.setColumnWidth(0, px(84 * self.nav.zoom))
        if 0 <= cur[0] < len(slots) and cur[1] >= 0:
            self.setCurrentCell(*cur)
        self.horizontalScrollBar().setValue(hpos)
        row_h = zoom_rows(self.nav, 36)
        self.verticalHeader().setDefaultSectionSize(row_h)
        for r in range(len(slots)):
            self.setRowHeight(r, row_h)
        h = (self.horizontalHeader().sizeHint().height() + row_h * max(1, min(len(slots), MAX_ROWS))
             + self.horizontalScrollBar().sizeHint().height() + 2 * self.frameWidth())
        if self.maximumHeight() != h or self.minimumHeight() != h:
            self.setFixedHeight(h)
            self.on_height()

    def _open(self, r: int, _c: int) -> None:
        acc = self._acc(r)[1]
        if acc is not None and AccountDialog(self.repo, acc, self).exec():
            self.on_saved()

    def keyPressEvent(self, ev) -> None:
        it = self.currentItem()
        if ev.matches(QKeySequence.Copy) and it is not None:
            acc = self._acc(it.row())[1]
            pw = acc is not None and it.column() == 1 + ACCOUNT_COLUMNS.index("비밀번호")
            copy_text(acc.password if pw else it.text())   # 가려진 비밀번호도 실제 값으로 복사
            return
        super().keyPressEvent(ev)
