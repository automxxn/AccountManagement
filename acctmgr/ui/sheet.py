"""계정 화면과 작업장이 같이 쓰는 시트(표) 부품.

- ACCOUNT_COLUMNS: 계정 정보 열 (두 화면이 같은 순서로 보여준다, 게임 목록에 따라 바뀜)
- fill_account_cells: 한 줄에 계정 정보를 채운다
- SheetNav: Ctrl + 휠 = 표 크기, 휠 버튼 누르고 끌기 = 보는 위치 이동
"""
from __future__ import annotations

import copy
import time

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemDelegate, QAbstractItemView, QApplication, QLineEdit, QMenu, QTableWidget, QTableWidgetItem,
)

from ..models import GAMES, Account, Character, Location, format_phone
from .common import BAN_USES_ROLE, NO_USE, T, USES_ROLE, WARN, game_icon, px, status_color
from .connect import settings

# 계정 정보 열은 게임 목록(GAMES)에 따라 달라진다. 다른 화면이 같은 객체를 보고 있으므로 내용만 바꾼다.
ACCOUNT_COLUMNS: list[str] = []
USE_COL = 1                     # 용도(게임) 열
ACC_CHAR: dict[int, str] = {}   # 열 번호 → 게임 (닉/레벨직업 칸)
ACC_BAN: dict[int, str] = {}    # 열 번호 → 게임 (정지 칸)
ACC_WIDE: list[int] = []        # 너무 넓어지지 않게 자를 열
# 예/아니오 표시 열 (열 이름 → 계정 필드, 켜졌을 때 보일 설명). 칸을 누르면 있음/없음 메뉴
FLAG_FIELDS = {"OTP": ("has_otp", "OTP를 갖고 있는 계정"), "지정PC": ("fixed_pc", "지정PC로 갖고 있는 계정")}
ACC_FLAG: dict[int, str] = {}   # 열 번호 → 필드
FLAG_MARK = "✔"


def rebuild_columns() -> None:
    """게임 목록이 바뀌면 다시 계산: 상태, 용도, 명의자 … 비밀번호, OTP, 지정PC, 메월코드 | 게임별 닉, 레벨/직업 |
    게임별 정지 | 위치 | 비고"""
    cols = ["상태", "용도", "명의자", "연락처", "유형", "아이디", "비밀번호", "OTP", "지정PC", "메월코드"]
    ACC_CHAR.clear()
    ACC_BAN.clear()
    ACC_FLAG.clear()
    for name, (fld, _) in FLAG_FIELDS.items():
        ACC_FLAG[cols.index(name)] = fld
    for g in GAMES:
        ACC_CHAR[len(cols)] = g
        cols.append(f"{g}닉")
        ACC_CHAR[len(cols)] = g
        cols.append(f"{g} 레벨/직업")
    for g in GAMES:
        ACC_BAN[len(cols)] = g
        cols.append(f"{g}정지")
    cols += ["위치", "비고"]
    ACCOUNT_COLUMNS[:] = cols
    ACC_WIDE[:] = list(ACC_CHAR) + [len(cols) - 1]


rebuild_columns()

ID_ROLE = Qt.UserRole          # 칸에 붙여 두는 계정 id
GROUP_END_ROLE = Qt.UserRole + 1  # 이 줄 아래에 묶음(컴퓨터) 구분선을 굵게


def ban_text(ban) -> str:
    if not ban.active():
        return ""
    return f"정지 ~{ban.until}" if ban.until else "정지 (기한 없음)"


CHAR_HELP = ("한 번 누르기: 칸 고르기\n두 번 누르기 또는 고른 칸을 한 번 더 누르기: 바로 수정 (대표 캐릭터)\n"
             "세 번 누르기: 캐릭터 추가/수정/대표 변경 창")


def _nick(cs) -> str:
    if not cs:
        return ""
    return cs[0].nickname + (f"  (대표 · 외 {len(cs) - 1})" if len(cs) > 1 else "")


def status_text(a: Account) -> str:
    return "삭제 요청" if a.delete_requested else a.status


def account_values(a: Account, show_pw: bool, worker_names: dict, uses: list[str]) -> list[str]:
    vals = ["● " + status_text(a), " · ".join(u or NO_USE for u in uses), a.owner, format_phone(a.contact), a.provider, a.login_id,
            a.password if show_pw else ("●" * 6 if a.password else ""),
            FLAG_MARK if a.has_otp else "", FLAG_MARK if a.fixed_pc else "", a.tag]
    for g in GAMES:
        cs = a.chars(g)
        vals += [_nick(cs), cs[0].lj if cs else ""]
    for g in GAMES:
        vals.append(ban_text(a.ban(g)))
    vals += [a.location_text(), a.note.replace("\n", " / ")]
    assert len(vals) == len(ACCOUNT_COLUMNS)
    return vals


def fill_account_cells(table: QTableWidget, row: int, offset: int, a: Account, show_pw: bool,
                       worker_names: dict, bold: QFont, extra_role: dict | None = None,
                       uses: list[str] | None = None) -> None:
    """row 줄의 offset 열부터 계정 정보를 채운다. uses: 용도 칸에 보일 게임들 (안 주면 그 계정의 모든 자리)."""
    unusable = a.withdrawn or a.auth_blocked or a.delete_requested
    uses = a.uses if uses is None else uses
    for i, v in enumerate(account_values(a, show_pw, worker_names, uses)):
        it = QTableWidgetItem(v)
        it.setData(ID_ROLE, a.id)
        for role, val in (extra_role or {}).items():
            it.setData(role, val)
        color = None
        if i == 0:
            color = T("danger") if a.delete_requested else status_color(a.status)
            it.setFont(bold)
        elif i == USE_COL:
            it.setData(USES_ROLE, list(uses))
            bad = [g for g in dict.fromkeys(uses) if g and a.ban(g).active()]
            it.setData(BAN_USES_ROLE, bad)
            tip = "눌러서 용도(게임) 바꾸기" if uses else "작업장 자리에 넣으면 용도를 정할 수 있어요"
            if bad:
                tip = "\n".join(f"{WARN} {a.ban_note(g)} — 용도(게임)를 다른 게임으로 바꿔 주세요" for g in bad) + "\n\n" + tip
            it.setToolTip(tip)
        elif i in ACC_FLAG:
            it.setTextAlignment(Qt.AlignCenter)
            name = ACCOUNT_COLUMNS[i]
            it.setToolTip((FLAG_FIELDS[name][1] if v else f"{name} 없음") + "\n눌러서 있음/없음 바꾸기")
            color = T("faint") if unusable else T("success")
            if v:
                it.setFont(bold)
        elif unusable:
            color = T("faint")
        elif i in ACC_BAN and v:
            color = T("danger")
        elif i in ACC_CHAR:
            cs = a.chars(ACC_CHAR[i])
            if len(cs) > 1:
                color = T("accent_text")
                if ACCOUNT_COLUMNS[i].endswith("닉"):
                    it.setFont(bold)
            it.setToolTip("\n".join(("★ " if k == 0 else "   ") + ch.text() for k, ch in enumerate(cs))
                          + ("\n\n" if cs else "") + CHAR_HELP)
        if color:
            it.setForeground(QColor(color))
        if a.withdrawn:
            it.setToolTip("탈퇴한 계정 (작업장에 넣을 수 없어요)")
        elif a.auth_blocked:
            it.setToolTip("인증불가 계정 (인증이 다시 되면 수정 창에서 '인증불가'를 풀어 주세요)")
        elif a.all_banned and i == 0:
            it.setToolTip("모든 게임이 정지된 계정")
        if a.delete_requested:
            it.setToolTip(f"근무자가 삭제를 요청했어요 ({a.delete_requested_at}). 아래 '삭제 승인'/'삭제 거절'로 처리하세요.")
        table.setItem(row, offset + i, it)


class SheetNav(QObject):
    """표 전용 조작. Ctrl + 휠 = 표 크기(따로 저장), 휠 버튼 누른 채 움직이기 = 보는 위치 이동."""

    MIN, MAX, STEP = 0.6, 2.0, 0.1

    def __init__(self, table: QTableWidget, settings_key: str, on_change, extra_css: str = ""):
        super().__init__(table)
        self.table = table
        self.extra_css = extra_css
        self.key = settings_key
        self.on_change = on_change
        self.drag = None
        try:
            self.zoom = float(settings().value(settings_key, 1.0))
        except (TypeError, ValueError):
            self.zoom = 1.0
        table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        table.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        vp = table.viewport()
        vp.installEventFilter(self)
        table.destroyed.connect(lambda *_: self.__dict__.pop("table", None))
        self._style()   # 저장해 둔 표 크기를 바로 적용 (줄 높이·열 너비는 표를 그릴 때 맞춤)

    def font_px(self) -> int:
        return px(14 * self.zoom)

    def bold_font(self) -> QFont:
        f = QFont(self.table.font())
        f.setPixelSize(self.font_px())
        f.setBold(True)
        return f

    def label(self) -> str:
        return f"표 크기 {round(self.zoom * 100)}%  ·  Ctrl+휠로 조절, 휠 누르고 끌면 이동"

    def _style(self) -> None:
        self.table._zoom = self.zoom
        fs = self.font_px()
        self.table.setStyleSheet(f"QTableWidget {{ font-size: {fs}px; }} QHeaderView::section {{ font-size: {fs}px; }}"
                                 + self.extra_css)

    def apply(self) -> None:
        self._style()
        self.table.verticalHeader().setDefaultSectionSize(px(38 * self.zoom))
        self.on_change()

    def set(self, z: float) -> None:
        self.zoom = round(min(self.MAX, max(self.MIN, z)), 2)
        settings().setValue(self.key, self.zoom)
        self.apply()

    def eventFilter(self, obj, ev) -> bool:
        # 창을 닫거나 프로그램을 끄는 중에는 표(또는 이 객체의 파이썬 쪽 정보)가 먼저 없어진 채로
        # 이벤트가 올 수 있다 → 그때는 아무것도 하지 않는다
        table = self.__dict__.get("table")
        if table is None:
            return False
        try:
            if obj is not table.viewport():
                return False
            return self._handle(obj, ev)
        except (RuntimeError, AttributeError):
            return False

    def _handle(self, obj, ev) -> bool:
        t = ev.type()
        if t == QEvent.Wheel and ev.modifiers() & Qt.ControlModifier:
            self.set(self.zoom + (self.STEP if ev.angleDelta().y() > 0 else -self.STEP))
            return True
        if t == QEvent.Wheel:
            # 표 위에서 휠은 그 표 안에서만: 끝에 닿아도 바깥(화면 전체 스크롤)으로 넘기지 않는다.
            # 그 방향으로 스크롤할 게 전혀 없는 표(줄이 다 보이는 표)면 바깥이 받게 둔다
            d = ev.angleDelta()
            bar = (self.table.horizontalScrollBar() if abs(d.x()) > abs(d.y())
                   else self.table.verticalScrollBar())
            if bar.maximum() > bar.minimum():
                QApplication.sendEvent(bar, ev)
                ev.accept()
                return True
            return False
        # 휠 버튼을 꾹 누른 채 움직이면 보는 위치를 상하좌우로 옮긴다 (표 밖으로 나가도 계속)
        if t == QEvent.MouseButtonPress and ev.button() == Qt.MiddleButton:
            self.drag = (ev.globalPosition().toPoint(), self.table.horizontalScrollBar().value(),
                         self.table.verticalScrollBar().value())
            obj.setCursor(Qt.SizeAllCursor)
            obj.grabMouse()
            return True
        if t == QEvent.MouseMove and self.drag:
            if not (ev.buttons() & Qt.MiddleButton):  # 버튼 뗀 신호를 놓친 경우
                self._end(obj)
                return False
            start, h0, v0 = self.drag
            d = ev.globalPosition().toPoint() - start
            self.table.horizontalScrollBar().setValue(h0 - d.x())
            self.table.verticalScrollBar().setValue(v0 - d.y())
            return True
        if t == QEvent.MouseButtonRelease and ev.button() == Qt.MiddleButton and self.drag:
            self._end(obj)
            return True
        return False

    def _end(self, obj) -> None:
        self.drag = None
        obj.releaseMouse()
        obj.setCursor(Qt.ArrowCursor)


def cap_widths(table: QTableWidget, offset: int, zoom: float) -> None:
    """내용에 맞춰 너비를 정하되 긴 열(캐릭터, 비고)은 너무 넓어지지 않게."""
    table.resizeColumnsToContents()
    for c in range(offset, table.columnCount()):   # 칸 안 여백만큼 모자라 끝 글자가 '…'로 잘리지 않게
        table.setColumnWidth(c, table.columnWidth(c) + px(14))
    for c in ACC_WIDE:
        table.setColumnWidth(offset + c, min(table.columnWidth(offset + c) + 8, px(250 * zoom)))


# ---------------------------------------------------------------- 칸 바로 고치기 (계정 화면과 작업장 공용)
# 바로 고칠 수 있는 계정 정보 열 (열 이름 → 계정 필드). 캐릭터 칸(닉, 레벨/직업)도 바로 고침.
INLINE_FIELDS = {"명의자": "owner", "연락처": "contact", "아이디": "login_id", "비밀번호": "password",
                 "메월코드": "tag", "비고": "note"}


def inline_target(col: int):
    """그 열을 바로 고칠 수 있으면 ('field', 필드) 또는 ('nick'/'lj', 게임), 아니면 None."""
    if not 0 <= col < len(ACCOUNT_COLUMNS):
        return None
    if col in ACC_CHAR:
        return ("nick" if ACCOUNT_COLUMNS[col].endswith("닉") else "lj", ACC_CHAR[col])
    name = ACCOUNT_COLUMNS[col]
    return ("field", INLINE_FIELDS[name]) if name in INLINE_FIELDS else None


def inline_value(a: Account, target) -> str:
    kind, key = target
    if kind == "field":
        return format_phone(a.contact) if key == "contact" else getattr(a, key) or ""
    cs = a.chars(key)
    if not cs:
        return ""
    return cs[0].nickname if kind == "nick" else cs[0].level_job


def inline_apply(a: Account, target, text: str) -> Account | None:
    """고친 값을 넣은 새 계정 (바뀐 게 없으면 None). 캐릭터 칸은 대표 캐릭터를 고친다 (없으면 새로)."""
    kind, key = target
    text = text if (kind == "field" and key in ("password", "note")) else text.strip()
    if kind == "field" and key == "contact":
        text = format_phone(text)
    if inline_value(a, target) == text:
        return None
    q = copy.deepcopy(a)
    if kind == "field":
        setattr(q, key, text)
        return q
    cs = q.chars(key)
    if cs:
        if kind == "nick":
            cs[0].nickname = text
        else:
            cs[0].level_job = text
    else:
        q.characters.append(Character(key, text if kind == "nick" else "", text if kind == "lj" else ""))
    return q


def is_editing(table: QTableWidget) -> bool:
    """칸을 바로 고치는 중인지 (이때 표를 다시 그리면 입력하던 글자가 사라진다)."""
    return any(not e.isHidden() for e in table.viewport().findChildren(QLineEdit))


class CharClicks(QObject):
    """캐릭터 칸 누르기: 한 번 = 칸 고르기, 고른 칸을 다시 누르거나 두 번 = 바로 고치기, 세 번 연속 = 캐릭터 창.

    key(r, c): 캐릭터 칸이면 그 줄을 나타내는 값, 아니면 None (다른 칸은 원래대로 표가 처리)
    on_pick / on_edit / on_open (r, c): 고르기 / 바로 고치기 / 캐릭터 창. on_edit은 고칠 수 있을 때만 True를 돌려준다.
    """

    def __init__(self, table: QTableWidget, key, on_pick, on_edit, on_open):
        super().__init__(table)
        self.table, self.key = table, key
        self.on_pick, self.on_edit, self.on_open = on_pick, on_edit, on_open
        self.picked = None          # (줄 key, 열)
        self.n = 0                  # 같은 칸을 연달아 누른 횟수
        self._last = (None, 0.0)    # 마지막으로 누른 칸, 시각
        self._down = None           # 누르고 아직 안 뗀 칸
        self._again = False         # 처음 누를 때 이미 골라져 있던 칸
        self._edit_at = None        # 고치는 중인 칸
        self._edit_time = 0.0
        table.char_clicks = self    # 칸 그릴 때 테두리 표시용
        table.viewport().installEventFilter(self)

    def is_picked(self, r: int, c: int) -> bool:
        return self.picked is not None and self.picked[1] == c and self.picked[0] == self.key(r, c)

    def clear(self) -> None:
        if self.picked is not None:
            self.picked = None
            self.table.viewport().update()

    def _press(self, cell) -> int:
        now, (last, at) = time.monotonic(), self._last
        self.n = self.n + 1 if cell == last and now - at < QApplication.doubleClickInterval() / 1000 else 1
        self._last = (cell, now)
        return self.n

    def _open(self, cell) -> None:
        self.n, self._last = 0, (None, 0.0)
        QTimer.singleShot(0, lambda: self.on_open(*cell))

    def eventFilter(self, obj, ev) -> bool:
        try:
            return self._handle(ev)
        except (RuntimeError, AttributeError):   # 창을 닫는 중에는 표가 먼저 없어질 수 있다
            return False

    def _handle(self, ev) -> bool:
        t = ev.type()
        if t in (QEvent.MouseButtonPress, QEvent.MouseButtonDblClick) and ev.button() == Qt.LeftButton:
            idx = self.table.indexAt(ev.position().toPoint())
            cell = (idx.row(), idx.column())
            if not idx.isValid() or self.key(*cell) is None:
                self._down = None
                self.n = 0
                self.clear()
                return False
            if self._press(cell) == 1:
                self._again = self.is_picked(*cell)
            self._down = cell
            return True
        if self._down is None:
            return False
        if t == QEvent.MouseMove:
            if not (ev.buttons() & Qt.LeftButton):   # 버튼 뗀 신호를 놓친 경우
                self._down = None
                return False
            return True
        if t == QEvent.MouseButtonRelease and ev.button() == Qt.LeftButton:
            cell, self._down = self._down, None
            idx = self.table.indexAt(ev.position().toPoint())
            if (idx.row(), idx.column()) == cell:
                self._click(cell)
            return True
        return False

    def _click(self, cell) -> None:
        if self.n >= 3:
            self._open(cell)
            return
        if self.n == 1:
            self.picked = (self.key(*cell), cell[1])
            self.on_pick(*cell)
            self.table.viewport().update()
        if (self.n == 2 and not self._again) or (self.n == 1 and self._again):
            self._edit_at, self._edit_time = cell, time.monotonic()
            self.on_edit(*cell)

    def editor_press(self, delegate, editor, ev) -> bool:
        """고치는 글자 칸 위에서 누름: 세 번째 연속 누르기면 저장하지 않고 닫은 뒤 캐릭터 창을 연다.
        글자를 이미 고쳤으면 창을 열지 않는다 (입력한 내용이 사라지지 않게)."""
        if ev.type() not in (QEvent.MouseButtonPress, QEvent.MouseButtonDblClick) or ev.button() != Qt.LeftButton:
            return False
        cell = self._edit_at
        n = self._press(cell)
        if n >= 3 and not editor.isModified():
            delegate.closeEditor.emit(editor, QAbstractItemDelegate.RevertModelCache)
            self._open(cell)
            return True
        # 막 연 칸을 두 번째로 누른 것 → 전체 선택된 그대로 둔다
        return n == 2 and time.monotonic() - self._edit_time < QApplication.doubleClickInterval() / 1000


def flag_menu(parent, acc: Account, field: str, on_set) -> QMenu:
    """OTP / 지정PC 칸을 눌렀을 때: 있음 / 없음. on_set(True/False)"""
    name = next(n for n, (f, _) in FLAG_FIELDS.items() if f == field)
    cur = bool(getattr(acc, field))
    m = QMenu(parent)
    m.setAttribute(Qt.WA_DeleteOnClose)
    m.addSection(f"{acc.login_id} · {name}")
    for val, text in ((True, f"{name} 있음"), (False, f"{name} 없음")):
        a = m.addAction(text + ("  ✓" if val == cur else ""))
        a.setEnabled(val != cur)
        a.triggered.connect(lambda _=False, v=val: on_set(v))
    return m


def flag_apply(a: Account, field: str, value: bool) -> Account | None:
    """OTP / 지정PC를 바꾼 새 계정 (그대로면 None)."""
    if bool(getattr(a, field)) == value:
        return None
    q = copy.deepcopy(a)
    setattr(q, field, value)
    return q


def usage_menu(parent, acc: Account, locs: list[Location], on_pick) -> QMenu:
    """용도(게임) 고르기 메뉴. locs: 바꿀 수 있는 자리들 (여러 개면 자리별로 나눠 보여 줌). on_pick(자리, 게임)"""
    m = QMenu(parent)
    m.setAttribute(Qt.WA_DeleteOnClose)
    for loc in sorted(locs, key=lambda x: (x.pc_no, x.slot)):
        sub = m.addMenu(f"{loc.text()}  ({loc.game or NO_USE})") if len(locs) > 1 else m
        other = {x.game: x.slot for x in acc.locations if (x.pc_id, x.slot) != (loc.pc_id, loc.slot)}
        for g in GAMES:
            ban = acc.ban(g)
            stop = (f"  {WARN} 정지" + (f" ~{ban.until}" if ban.until else "")) if ban.active() else ""
            a = sub.addAction(game_icon(g), g.replace("&", "&&") + (f"  ({other[g]}자리에서 사용 중)" if g in other else "")
                              + stop + ("  ✓" if g == loc.game else ""))
            a.setEnabled(g not in other)
            a.triggered.connect(lambda _=False, loc=loc, g=g: on_pick(loc, g))
        if loc.game and not other:
            sub.addSeparator()
            sub.addAction("용도 비우기").triggered.connect(lambda _=False, loc=loc: on_pick(loc, ""))
    return m
