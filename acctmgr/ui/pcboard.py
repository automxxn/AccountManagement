"""PC 조종 '현황판' 보기: 컴퓨터마다 블록(카드) 하나. 카드를 누르면 체크(명령 보낼 대상) + 아래에 명령 기록.

표 보기와 같은 데이터(AgentsTab.pcs / agents / commands / checked)를 그대로 쓴다.
카드는 컴퓨터 목록이 바뀔 때만 새로 만들고, 몇 초마다는 글자와 색만 바꾼다 (깜빡임 없게).
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFrame, QGraphicsOpacityEffect, QGridLayout, QHBoxLayout, QLabel, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

from ..models import COMMAND_STATUS, GAMES
from .charimg import image_menu, images
from . import sheet as _sheet
from .common import T, button, game_colors, px, wheel_only_when_focused
from .schedlines import COLOR, card_key

CARD_MIN = 170   # 카드 하나의 가장 좁은 폭 (화면 배율 반영 전)
CARD_SIZES = {0: 200, -1: CARD_MIN, -2: 260}   # 창에 맞춤: 보통 / 작은 카드 / 큰 카드
FULL_W = 180     # 카드 폭이 이보다 좁아야 하면 그 비율만큼 내용(글자·이미지·여백)을 줄임
MIN_K = 0.45     # 아무리 줄여도 이만큼까지 (더 좁으면 옆으로 넘김)
SLOT_IMG = 44  # 자리 이미지 한 변 (화면 배율 반영 전)
SLOT_ROWS = 2  # 카드마다 자리 칸을 적어도 이만큼 (보이는 컴퓨터 중 가장 많은 자리 수에 맞춰 모든 카드가 같은 높이)


def kpx(n: float, k: float) -> int:
    """화면 배율 + 카드 줄임 비율을 적용한 크기"""
    return max(1, round(px(n) * k))


def fit_box(board: "PcBoard", key: str) -> QComboBox:
    """한 줄 개수를 정했는데 창이 좁을 때: 카드를 줄여서 다 보일지, 크기 그대로 두고 끌어서 볼지 (이 PC에 기억)."""
    st = _sheet.settings()
    box = QComboBox()
    box.addItem("줄여서 다 보기", "shrink")
    box.addItem("끌어서 보기", "drag")
    box.setToolTip("창이 좁아서 카드가 다 안 들어갈 때\n줄여서 다 보기 = 글자와 이미지를 줄여 한 줄에 다 보여요\n"
                   "끌어서 보기 = 크기는 그대로. 휠 버튼을 누른 채 끌거나 Shift+휠, 아래 막대로 옆을 봐요")
    box.setCurrentIndex(max(0, box.findData(st.value(key, "shrink"))))
    board.shrink = box.currentData() == "shrink"

    def changed(_i: int) -> None:
        _sheet.settings().setValue(key, box.currentData())
        board.shrink = box.currentData() == "shrink"
        board._place(force=True)

    box.currentIndexChanged.connect(changed)
    wheel_only_when_focused(box)
    box.setVisible(board.fixed_cols > 0)
    return box


def pc_tab_allowed(repo) -> bool:
    """PC 조종 탭이 보이는 사람: 관리자, 또는 'PC 조종'·'실행기 연결' 권한을 받은 사람 (서버 팀일 때)."""
    me = repo.me
    return bool(getattr(repo, "is_cloud", False) and (me.is_admin or me.can("can_control_pc") or me.can("can_link_agent")))


class ElidedLabel(QLabel):
    """칸보다 긴 글은 줄여서 보여 줌 (전체는 툴팁).
    lines=2면 한 줄에 안 들어갈 때 두 줄까지 쓰고, 그래도 넘치면 끝을 '…'로."""

    def __init__(self, text: str = "", name: str = "", lines: int = 1):
        super().__init__(text)
        if name:
            self.setObjectName(name)
        self.max_lines = max(1, lines)
        self._n = 1
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed if lines > 1 else QSizePolicy.Preferred)
        self.setMinimumWidth(1)

    def _lines(self, w: int) -> list[str]:
        fm = self.fontMetrics()
        text = " ".join(self.text().split("\n"))
        if w <= 0 or self.max_lines == 1 or fm.horizontalAdvance(text) <= w:
            return [fm.elidedText(text, Qt.ElideRight, max(w, 1))]
        lo, hi = 1, len(text)            # 첫 줄에 들어가는 가장 긴 앞부분
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if fm.horizontalAdvance(text[:mid]) <= w:
                lo = mid
            else:
                hi = mid - 1
        cut = lo
        sp = text.rfind(" ", 0, cut + 1)  # 되도록 띄어쓰기에서 나눔
        if sp > cut // 2:
            cut = sp
        return [text[:cut].rstrip(), fm.elidedText(text[cut:].lstrip(), Qt.ElideRight, w)]

    def _relayout(self) -> None:
        if self.max_lines == 1:
            return
        n = len(self._lines(self.contentsRect().width()))
        if n != self._n:
            self._n = n
            self.updateGeometry()
            w = self.parentWidget()   # 자리 칸 → 카드 → 카드판까지 높이를 다시 계산하게
            for _ in range(3):
                if w is None:
                    break
                w.updateGeometry()
                w = w.parentWidget()

    def sizeHint(self):
        s = super().sizeHint()
        if self.max_lines > 1:
            m = self.contentsMargins()
            s.setHeight(self._n * self.fontMetrics().lineSpacing() + m.top() + m.bottom())
        return s

    def minimumSizeHint(self):
        s = super().minimumSizeHint()
        if self.max_lines > 1:
            s.setHeight(self.sizeHint().height())
        return s

    def setText(self, text: str) -> None:
        super().setText(text)
        self._relayout()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._relayout()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setPen(self.palette().color(self.foregroundRole()))
        r = self.contentsRect()
        lines = self._lines(r.width())
        if len(lines) == 1:
            p.drawText(r, int(Qt.AlignLeft | Qt.AlignVCenter), lines[0])
            return
        ls = self.fontMetrics().lineSpacing()
        top = r.top() + max(0, (r.height() - ls * len(lines)) // 2)
        for i, t in enumerate(lines):
            p.drawText(r.left(), top + i * ls, r.width(), ls, int(Qt.AlignLeft | Qt.AlignVCenter), t)


def _repolish(w: QWidget, **props) -> None:
    changed = False
    for k, v in props.items():
        if w.property(k) != v:
            w.setProperty(k, v)
            changed = True
    if changed:
        w.style().unpolish(w)
        w.style().polish(w)
        w.update()


class Portrait(QWidget):
    """자리 칸의 작은 정사각형 이미지. 아래 왼쪽 = A/B/자리 번호. 누르면 이미지 메뉴.
    실행기가 꺼져 있으면 흐리게 (밝은 이미지 = 지금 켜져 있는 컴퓨터)."""

    def __init__(self, card: "PcCard", slot: int):
        super().__init__()
        self.card, self.slot = card, slot
        self.pix = None
        self.tag = ""
        self.empty = True
        self.hint = ""
        self.dim = False
        self.k = 1.0
        self.rescale(1.0)
        self.setCursor(Qt.PointingHandCursor)

    def rescale(self, k: float) -> None:
        self.k = k
        self.setFixedSize(kpx(SLOT_IMG, k), kpx(SLOT_IMG, k))
        self.update()

    def set(self, pix, tag: str, empty: bool, hint: str, dim: bool = False) -> None:
        key = (id(pix) if pix is not None else None, tag, empty, hint, dim)
        if key != getattr(self, "_key", None):
            self._key = key
            self.pix, self.tag, self.empty, self.hint, self.dim = pix, tag, empty, hint, dim
            self.update()

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.LeftButton:
            self.card.board.on_image(self.card.pc_id, self.slot)
            e.accept()
            return
        super().mousePressEvent(e)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)   # 칸을 꽉 채움
        rad = kpx(6, self.k)
        path = QPainterPath()
        path.addRoundedRect(r, rad, rad)
        if self.empty:
            pen = QPen(QColor(T("slot_empty_line")), 1.2, Qt.DashLine)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)
        else:
            p.fillPath(path, QColor(T("slot_locked")))
            if self.pix is not None:
                p.save()
                p.setClipPath(path)
                if self.dim:
                    p.setOpacity(0.4)
                n = max(r.width(), r.height())          # 정사각형 그림을 칸에 꽉 차게 (넘치는 부분은 잘림)
                p.drawPixmap(QRectF(r.center().x() - n / 2, r.center().y() - n / 2, n, n).toRect(), self.pix)
                p.restore()
        if self.pix is None and self.hint:
            f = QFont(self.font())
            f.setPixelSize(kpx(16, self.k) if len(self.hint) == 1 else kpx(10, self.k))
            p.setFont(f)
            p.setPen(QColor(T("faint")))
            p.drawText(r, Qt.AlignCenter | Qt.TextWordWrap, self.hint)
        if self.tag:                          # A / B / 3 … (아래 왼쪽)
            f = QFont(self.font())
            f.setPixelSize(max(7, kpx(10, self.k)))
            f.setBold(True)
            p.setFont(f)
            fm = p.fontMetrics()
            h = fm.height() + kpx(2, self.k)
            w = max(h, fm.horizontalAdvance(self.tag) + kpx(6, self.k))
            box = QRectF(r.left() + kpx(2, self.k), r.bottom() - kpx(2, self.k) - h, w, h)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(T("surface")))
            p.drawRoundedRect(box, kpx(4, self.k), kpx(4, self.k))
            p.setPen(QColor(T("ink")))
            p.drawText(box, Qt.AlignCenter, self.tag)
        p.end()


def slot_h(k: float = 1.0) -> int:
    """자리 한 줄 높이 (이미지 + 위아래 여백 + 테두리)"""
    return kpx(SLOT_IMG, k) + 2 * kpx(3, k) + 2


class SlotTile(QFrame):
    """자리 하나 (한 줄): 왼쪽 작은 이미지 + 오른쪽 [용도] 대표 캐릭터 닉네임 / 레벨·직업(또는 정지)."""

    def __init__(self, card: "PcCard", slot: int):
        super().__init__()
        self.setObjectName("cardSlot")
        self.k = 1.0
        h = QHBoxLayout(self)
        self.portrait = Portrait(card, slot)
        h.addWidget(self.portrait, 0, Qt.AlignVCenter)
        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(px(2))
        top = self.top = QHBoxLayout()
        low = self.low = QHBoxLayout()
        self.use = QLabel()
        self.nick = ElidedLabel("", "cardAcc")
        top.addWidget(self.use, 0, Qt.AlignVCenter)
        top.addWidget(self.nick, 1)
        self.sub = ElidedLabel("", "cardSmall")
        col.addStretch(1)
        col.addLayout(top)
        low.addWidget(self.sub, 1)
        col.addLayout(low)
        col.addStretch(1)
        h.addLayout(col, 1)
        self._use = None
        self.rescale(1.0)

    def rescale(self, k: float) -> None:
        self.k = k
        self.setFixedHeight(slot_h(k))
        self.portrait.rescale(k)
        self.layout().setContentsMargins(kpx(3, k), kpx(3, k), kpx(6, k), kpx(3, k))
        self.layout().setSpacing(kpx(7, k))
        self.top.setSpacing(kpx(5, k))
        self.low.setSpacing(kpx(4, k))
        a, b = (self.low, self.top) if k < 0.9 else (self.top, self.low)   # 좁으면 용도 꼬리표를 아랫줄로 (닉네임이 보이게)
        if a.indexOf(self.use) < 0:
            b.removeWidget(self.use)
            a.insertWidget(0, self.use, 0, Qt.AlignVCenter)
        if self._use is not None:
            self.set_use(self._use[0])

    def set_use(self, use: str | None) -> None:
        """용도(게임) 꼬리표. None = 숨김 (빈 자리), '' = 미정."""
        key = (use, T("muted"), px(11), self.k)     # 테마·화면 배율이 바뀌어도 다시 칠하게
        if key == self._use:
            return
        self._use = key
        if use is None:
            self.use.hide()
            return
        if use:
            bg, fg = game_colors(use)
            css = f"background:{bg}; color:{fg}; border:none;"
        else:
            css = f"background:transparent; color:{T('muted')}; border:1px solid {T('input_border')};"
        self.use.setText(use or "미정")
        self.use.setStyleSheet(css + f"border-radius:{kpx(7, self.k)}px; padding:0 {kpx(5, self.k)}px; "
                               f"font-size:{max(8, kpx(11, self.k))}px; font-weight:bold;")
        self.use.show()


def slot_view(pc, slot: int, accs: dict):
    """자리 칸에 보일 것: (계정, 용도 게임, 대표 캐릭터). 용도가 미정이면 캐릭터가 있는 첫 게임."""
    aid = pc.slots[slot - 1] if len(pc.slots) >= slot else None
    use = pc.uses[slot - 1] if len(getattr(pc, "uses", [])) >= slot else ""
    acc = accs.get(aid) if aid else None
    if acc is None:
        return aid, None, use, None
    game = use or next((g for g in GAMES if acc.main(g)), GAMES[0] if GAMES else "")
    return aid, acc, game, acc.main(game)


def _color(lab: QLabel, key: str | None, bold: bool = False) -> None:
    css = (f"color:{T(key)};" if key else "") + ("font-weight:bold;" if bold else "")
    if lab.styleSheet() != css:
        lab.setStyleSheet(css)


class PcCard(QFrame):
    def __init__(self, board: "PcBoard", pc_id: int):
        super().__init__()
        self.board = board
        self.pc_id = pc_id
        self.setObjectName("pcCard")
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.k = 1.0
        self.rows = SLOT_ROWS
        v = QVBoxLayout(self)
        top = self.top = QHBoxLayout()
        self.box = QCheckBox()
        self.box.setToolTip("체크하면 위 버튼(시작·로그인 등)이 이 컴퓨터에도 가요. 카드 아무 데나 눌러도 돼요")
        self.box.toggled.connect(lambda on: board.on_check(self.pc_id, on))
        self.no = QLabel()
        self.no.setObjectName("cardNo")
        self.name = ElidedLabel("", "cardName")
        self.set_btn = button("설정", "", lambda: board.on_settings(self.pc_id), "이 컴퓨터의 실행기 설정")
        self.set_btn.setObjectName("cardBtn")
        top.addWidget(self.box)
        top.addWidget(self.no)
        top.addWidget(self.name, 1)
        top.addWidget(self.set_btn)
        v.addLayout(top)

        self.state = ElidedLabel()
        v.addWidget(self.state)

        slot_area = QWidget()               # 자리 수만큼 한 줄씩 (작은 이미지 + 글)
        self.slot_box = QVBoxLayout(slot_area)
        self.slot_box.setContentsMargins(0, 0, 0, 0)
        self.slot_box.setAlignment(Qt.AlignTop)
        self.slot_area = slot_area
        self.tiles: list[SlotTile] = []
        v.addWidget(slot_area)

        self.sched_box = QVBoxLayout()      # 오늘 시간표: 군마다 한 줄 (A ● 08:36~19:38)
        self.sched_labels: list[ElidedLabel] = []
        v.addLayout(self.sched_box)

        self.now = ElidedLabel("", "cardSmall")
        v.addWidget(self.now)
        self.line = QFrame()
        self.line.setObjectName("cardLine")
        self.line.setFixedHeight(1)
        v.addWidget(self.line)
        self.last = ElidedLabel("", "cardSmall")   # 마지막 명령 · 상태 · 결과 (전체는 툴팁)
        v.addWidget(self.last)
        self.rescale(board.k, board.card_min())
        self.apply_mode()

    def rescale(self, k: float, min_w: int) -> None:
        """카드 내용 크기 (1 = 원래 크기). 글자 크기는 현황판 전체 스타일에서 (PcBoard._apply_scale)."""
        self.k = k
        self.setMinimumWidth(min_w)
        self.layout().setContentsMargins(kpx(10, k), kpx(8, k), kpx(10, k), kpx(8, k))
        self.layout().setSpacing(kpx(4, k))
        self.top.setSpacing(kpx(5, k))
        self.slot_box.setSpacing(kpx(4, k))
        self.sched_box.setSpacing(kpx(1, k))
        self.set_btn.setText("설정" if k >= 0.75 else "⚙")
        for t in self.tiles:
            t.rescale(k)
        self.reserve(self.rows)

    def apply_mode(self) -> None:
        """시간표만 보기: 명령 보내기와 관련된 것(체크·설정·실행기 상태·명령 기록)은 빼고 보기만."""
        ctl = self.board.mode != "schedule"
        for w in (self.box, self.set_btn, self.state, self.now, self.line, self.last):
            w.setVisible(ctl)
        if ctl:
            self.set_faded(False)

    def set_faded(self, on: bool) -> None:
        """시간표 화면: 접속할 시간이 아닌 카드는 통째로 흐리게 (비활성처럼)."""
        if on == getattr(self, "_faded", False):
            return
        self._faded = on
        if on:
            eff = QGraphicsOpacityEffect(self)
            eff.setOpacity(0.45)
            self.setGraphicsEffect(eff)
        else:
            self.setGraphicsEffect(None)

    def set_sched(self, lines: list[tuple], rows: int = 0) -> None:
        """오늘 시간표 줄 [(key, 글, 툴팁)]. rows = 모든 카드가 같은 높이가 되게 잡아 둘 줄 수"""
        rows = max(rows, len(lines))
        while len(self.sched_labels) < rows:
            lab = ElidedLabel("", "cardSched")
            self.sched_labels.append(lab)
            self.sched_box.addWidget(lab)
        for i, lab in enumerate(self.sched_labels):
            if i >= rows:
                lab.hide()
                continue
            if i >= len(lines):            # 빈 줄 (자리만)
                lab.setText(" ")
                lab.setToolTip("")
                lab.show()
                continue
            key, text, tip = lines[i]
            lab.setText(text)
            lab.setToolTip(tip)
            _color(lab, COLOR.get(key), bold=key == "on")
            lab.show()

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.LeftButton:
            self.board.on_pick(self.pc_id)
            if self.board.mode != "schedule":
                self.box.toggle()
            e.accept()
            return
        super().mousePressEvent(e)

    def set_checked(self, on: bool) -> None:
        if self.box.isChecked() != on:
            self.box.blockSignals(True)
            self.box.setChecked(on)
            self.box.blockSignals(False)
        _repolish(self, checked=on)

    def set_current(self, on: bool) -> None:
        _repolish(self, current=on)

    def reserve(self, rows: int) -> None:
        """자리 수가 달라도 카드 높이가 같게 rows줄 높이를 잡아 둔다."""
        self.rows = rows
        h = rows * slot_h(self.k) + (rows - 1) * kpx(4, self.k)
        if self.slot_area.minimumHeight() != h:
            self.slot_area.setMinimumHeight(h)

    def set_slot_count(self, n: int) -> None:
        if n == len(self.tiles):
            return
        for t in self.tiles:
            t.setParent(None)
            t.deleteLater()
        self.tiles = [SlotTile(self, i + 1) for i in range(n)]
        for t in self.tiles:
            t.rescale(self.k)
            self.slot_box.addWidget(t)


class _BoardNav(QObject):
    """현황판 이동 (표와 같은 느낌, 크기 조절은 없음).
    휠 = 위아래, Shift+휠(또는 좌우 휠) = 좌우, 휠 버튼 누른 채 끌기 = 상하좌우.
    현황판 안에서 휠은 현황판만 움직인다 (끝에 닿아도 화면 전체로 넘기지 않음. 움직일 게 없으면 화면 전체가 받음)."""

    def __init__(self, area: QScrollArea):
        super().__init__(area)
        self.area = area
        self.drag = None
        area.viewport().installEventFilter(self)

    def eventFilter(self, obj, ev) -> bool:
        try:
            return self._handle(obj, ev)
        except (RuntimeError, AttributeError):
            return False

    def _handle(self, obj, ev) -> bool:
        a = self.area
        t = ev.type()
        if t == QEvent.Wheel:
            if ev.modifiers() & Qt.ControlModifier:
                return False
            d = ev.pixelDelta()
            pixels = not d.isNull()
            if not pixels:
                d = ev.angleDelta()
            dx, dy = d.x(), d.y()
            if ev.modifiers() & Qt.ShiftModifier and dx == 0:
                dx, dy = dy, 0
            horiz = abs(dx) > abs(dy)
            bar = a.horizontalScrollBar() if horiz else a.verticalScrollBar()
            if bar.maximum() <= bar.minimum():
                return False
            delta = dx if horiz else dy
            if not pixels:
                delta = delta / 120 * QApplication.wheelScrollLines() * px(24)
            bar.setValue(round(bar.value() - delta))
            ev.accept()
            return True
        if t == QEvent.MouseButtonPress and ev.button() == Qt.MiddleButton:
            self.drag = (ev.globalPosition().toPoint(), a.horizontalScrollBar().value(), a.verticalScrollBar().value())
            obj.setCursor(Qt.SizeAllCursor)
            obj.grabMouse()
            return True
        if t == QEvent.MouseMove and self.drag:
            if not (ev.buttons() & Qt.MiddleButton):   # 버튼 뗀 신호를 놓친 경우
                self._end(obj)
                return False
            start, h0, v0 = self.drag
            d = ev.globalPosition().toPoint() - start
            a.horizontalScrollBar().setValue(h0 - d.x())
            a.verticalScrollBar().setValue(v0 - d.y())
            return True
        if t == QEvent.MouseButtonRelease and ev.button() == Qt.MiddleButton and self.drag:
            self._end(obj)
            return True
        return False

    def _end(self, obj) -> None:
        self.drag = None
        obj.releaseMouse()
        obj.unsetCursor()


class PcBoard(QScrollArea):
    """카드들을 가로 N칸으로 깔아 둔다 (자동 = 창에 들어가는 만큼. 개수를 정하면 항상 그 개수: 줄여서 다 보이거나, 크기 그대로 두고 끌어서 봄)."""

    def __init__(self, tab, mode: str = "control"):
        super().__init__()
        self.tab = tab
        # control = PC 조종만 (체크·설정·명령 기록), schedule = 시간표만 (보기만), both = 둘 다 (조종 + 오늘 시간표)
        self.mode = mode
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        host = QWidget()
        host.setObjectName("scrollHost")
        self.grid = QGridLayout(host)
        self.grid.setContentsMargins(0, 0, px(4), 0)
        self.grid.setSpacing(px(10))
        self.grid.setAlignment(Qt.AlignTop)
        self.setWidget(host)
        self.cards: dict[int, PcCard] = {}
        self.order: list[int] = []
        self.fixed_cols = 0      # 0 이하 = 창에 맞춤 (CARD_SIZES), 1 이상 = 한 줄에 항상 그 개수
        self.shrink = True       # 개수를 정했는데 창이 좁으면: 카드를 줄임 / (False) 크기 그대로 두고 옆으로 끌기
        self.k = 1.0             # 지금 카드 줄임 비율
        self._style_key = None
        self._late = QTimer(self)      # 창을 끄는 동안 매번 다시 그리지 않게
        self._late.setSingleShot(True)
        self._late.setInterval(40)
        self._late.timeout.connect(self._place)
        self._cols = 0
        self.current: int | None = None
        self.nav = _BoardNav(self)

    def set_mode(self, mode: str) -> None:
        if mode == self.mode:
            return
        self.mode = mode
        for card in self.cards.values():
            card.apply_mode()

    # ------------------------------------------------------------ 배치
    def cols(self) -> int:
        if self.fixed_cols > 0:
            return self.fixed_cols
        sp = px(10)
        return max(1, (self._room() + sp) // (px(CARD_SIZES.get(self.fixed_cols, CARD_MIN)) + sp))

    def _room(self) -> int:
        """카드를 놓을 폭. 세로 막대 자리는 늘 빼 둠 (막대가 생겼다 없어졌다 하며 크기가 흔들리지 않게)."""
        return self.contentsRect().width() - self.verticalScrollBar().sizeHint().width() - px(4)

    def _scale(self, n: int) -> float:
        if self.fixed_cols <= 0 or not self.shrink:
            return 1.0
        k = self._room() / (n * px(FULL_W) + (n - 1) * px(10))
        return max(MIN_K, min(1.0, int(k * 50) / 50))

    def card_min(self) -> int:
        return px(CARD_MIN) if self.k >= 1 else kpx(FULL_W * 0.92, self.k)   # 반올림으로 몇 픽셀 넘치지 않게 여유 (남는 폭은 나눠 채움)

    def _apply_scale(self, k: float) -> None:
        key = (k, px(100))
        if key == self._style_key:
            return
        self._style_key, self.k = key, k
        self.grid.setSpacing(kpx(10, k))
        css = ""
        if k < 1:
            def f(n):
                return max(9, kpx(n, k))
            c = "QFrame#pcCard "
            css = (f"{c}QLabel {{ font-size: {f(13)}px; }} {c}QLabel#cardNo {{ font-size: {f(15)}px; }} "
                   f"{c}QLabel#cardName {{ font-size: {f(14)}px; }} {c}QLabel#cardAcc {{ font-size: {f(13)}px; }} "
                   f"{c}QLabel#cardSmall, {c}QLabel#cardSched {{ font-size: {f(12)}px; }} "
                   f"{c}QPushButton#cardBtn {{ font-size: {f(13)}px; padding: {kpx(2, k)}px {kpx(6, k)}px; }} "
                   f"{c}QCheckBox {{ spacing: 0px; }} "
                   f"{c}QCheckBox::indicator {{ width: {kpx(16, k)}px; height: {kpx(16, k)}px; }}")
        self.widget().setStyleSheet(css)
        for card in self.cards.values():
            card.rescale(k, self.card_min())

    def _reserve(self) -> None:
        """같은 줄의 카드끼리 높이를 맞춤 (자리가 많은 컴퓨터가 있는 줄만 높아짐)."""
        n = max(1, self._cols)
        for i in range(0, len(self.order), n):
            row = [self.cards[p] for p in self.order[i:i + n]]
            rows = max([SLOT_ROWS] + [len(c.tiles) for c in row])
            for c in row:
                c.reserve(rows)

    def set_fixed_cols(self, n: int) -> None:
        self.fixed_cols = n
        self._place(force=True)

    def _place(self, force: bool = False) -> None:
        n = self.cols()
        self._apply_scale(self._scale(n))
        if n == self._cols and not force:
            return
        old = max(self._cols, 1)
        self._cols = n
        for card in self.cards.values():   # removeWidget은 배치 항목까지 지움 (takeAt만 하면 예전 항목이 남아 높이가 안 바뀜)
            self.grid.removeWidget(card)
        for c in range(max(old, n)):
            self.grid.setColumnStretch(c, 1 if c < n else 0)
        for i, pid in enumerate(self.order):
            self.grid.addWidget(self.cards[pid], i // n, i % n, Qt.AlignTop)   # 높이가 달라도 위쪽에 맞춤
        self._reserve()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._late.start()

    def set_pcs(self, ids: list[int]) -> None:
        if ids == self.order:
            return
        for pid in list(self.cards):
            if pid not in ids:
                card = self.cards.pop(pid)
                card.setParent(None)
                card.deleteLater()
        for pid in ids:
            if pid not in self.cards:
                self.cards[pid] = PcCard(self, pid)
        self.order = list(ids)
        self._place(force=True)

    # ------------------------------------------------------------ 카드 → 탭
    def on_check(self, pc_id: int, on: bool) -> None:
        self.cards[pc_id].set_checked(on)
        self.tab._card_check(pc_id, on)

    def on_pick(self, pc_id: int) -> None:
        self.set_current(pc_id)
        self.tab._card_pick(pc_id)

    def on_image(self, pc_id: int, slot: int) -> None:
        """자리 이미지를 누름: 그 자리 용도의 대표 캐릭터 이미지를 넣거나 바꾸는 메뉴."""
        pc = next((p for p in self.tab.pcs if p.id == pc_id), None)
        if pc is None:
            return
        aid, acc, game, ch = slot_view(pc, slot, self.tab.accs)
        if acc is None:
            what = "빈 자리예요" if aid is None else "볼 수 없는 계정이에요"
        elif ch is None or ch.id is None:
            what = f"{game} 캐릭터가 없어요. 계정 화면에서 캐릭터를 먼저 넣어 주세요"
        else:
            what = f"{slot}자리 · {game} 대표 캐릭터 · {ch.nickname or acc.login_id}"
        m = image_menu(self, self.tab.repo, ch.id if acc is not None and ch is not None else None, what,
                       lambda: getattr(self.tab, "_render_board", self.render)())
        m.popup(QCursor.pos())

    def on_settings(self, pc_id: int) -> None:
        pc = next((p for p in self.tab.pcs if p.id == pc_id), None)
        if pc:
            self.tab._settings(pc)

    def set_current(self, pc_id: int | None) -> None:
        self.current = pc_id
        for pid, card in self.cards.items():
            card.set_current(pid == pc_id)

    # ------------------------------------------------------------ 내용
    def render(self, pcs=None) -> dict:
        """카드 내용을 지금 상태로. 켜짐/작업 중/꺼짐/없음 개수를 돌려준다. pcs = 보일 컴퓨터만 (거르기)"""
        tab = self.tab
        pcs = tab.pcs if pcs is None else pcs
        self.set_pcs([p.id for p in pcs])
        counts = {"on": 0, "busy": 0, "off": 0, "none": 0}
        mine = getattr(tab.repo, "team_id", None)
        lines_of = getattr(tab, "sched_lines", None) if self.mode != "control" else None   # PC 조종만 = 시간표 줄 없음
        all_lines = {pc.id: lines_of(pc) for pc in pcs} if lines_of else {}
        sched_rows = max((len(x) for x in all_lines.values()), default=0)
        for pc in pcs:
            card = self.cards[pc.id]
            card.no.setText(f"{pc.no:02d}" if isinstance(pc.no, int) else str(pc.no))
            card.name.setText(pc.name)
            card.name.setToolTip(pc.name)
            ag = tab.agents.get(pc.id)
            s = (ag.state or {}) if ag else {}
            if ag is None:
                key, text = "none", "○ 실행기 없음" + (f" · MAC {pc.mac} 기다리는 중" if pc.mac else "")
                tip = ("이 컴퓨터에 연결된 실행기가 없어요."
                       + (f"\nMAC {pc.mac} 실행기가 켜지면 자동으로 연결돼요." if pc.mac else ""))
                color = "faint"
            else:
                bits = []
                if ag.online:
                    key = "busy" if s.get("busy") else "on"
                    bits.append("● 작업 중" if key == "busy" else "● 켜짐")
                    if s.get("realtime") is False:
                        bits.append("20초마다")
                    if s.get("window") is not None:
                        bits.append("창 열림" if s.get("window") else "트레이")
                    color = "accent_text" if key == "busy" else "success"
                else:
                    key = "off"
                    bits.append("● 꺼짐 (" + _ago_short(ag.seconds_ago) + ")")
                    color = "danger"
                if ag.team_id != mine:
                    bits.append("⚠ 실행기 팀 다름")
                text = " · ".join(bits)
                tip = (f"MAC: {ag.mac or '(모름 — 예전 실행기)'}"
                       + ("  (이 컴퓨터에 고정됨)" if pc.mac and pc.mac in ag.macs else "  (MAC 미확인)")
                       + f"\n공인 IP: {ag.public_ip or '(모름)'}"
                       + f"\nWindows PC 이름: {ag.machine}\n실행기 버전: v{ag.version}")
            counts[key] += 1
            card.state.setText(text)
            card.state.setToolTip(tip)
            _color(card.state, color, bold=True)
            lines = all_lines.get(pc.id, [])
            card.set_sched(lines, sched_rows)
            if self.mode == "schedule":
                # 시간표 화면: 시간표상 지금 접속할 시간이면 초록 카드, 아니면 어둡게
                sk = card_key(lines)
                dim = sk not in ("on", "late")     # 처리 지연이 있으면 어둡게 하지 않고 주황 테두리
                _repolish(card, off=dim, sched=sk)
                card.set_faded(dim)
            else:
                # 실행기가 꺼졌거나 없으면 어둡게. 같이 보기면 테두리로 시간표도 (초록 = 접속할 시간, 주황 = 처리 지연)
                dim = key in ("off", "none")
                sk = card_key(lines) if self.mode == "both" else ""
                _repolish(card, off=dim, sched=sk if sk in ("on", "late") else "")

            card.set_slot_count(len(pc.slots))
            accs = getattr(tab, "accs", {})
            size = px(SLOT_IMG)
            can = tab.repo.me.can("can_edit_account")
            for i, tile in enumerate(card.tiles, start=1):
                aid, acc, game, ch = slot_view(pc, i, accs)
                tag = "A" if i == 1 else "B" if i == 2 else str(i)
                use = pc.uses[i - 1] if len(pc.uses) >= i else ""
                if aid is None:
                    tile.portrait.set(None, tag, True, "")
                    tile.set_use(None)
                    tile.nick.setText("비어 있음")
                    _color(tile.nick, "faint")
                    tile.sub.setText("")
                    tile.setToolTip(f"{i}자리: 비어 있음")
                    continue
                tile.set_use(use)
                if acc is None:
                    tile.portrait.set(None, tag, False, "", dim)
                    tile.nick.setText("다른 담당자 계정")
                    tile.sub.setText("")
                    _color(tile.nick, "muted")
                    continue
                pix = images().pixmap(ch.id, max(size, px(60))) if ch else None
                hint = ("+" if can else "") if ch else ""
                tile.portrait.set(pix, tag, False, hint, dim)
                more = len(acc.chars(game)) - 1
                tile.nick.setText((ch.nickname if ch else acc.login_id) + (f"  외 {more}" if more > 0 else ""))
                _color(tile.nick, None, bold=True)
                ban = acc.ban(game) if game else None
                banned = ban is not None and ban.active()
                if banned:
                    tile.sub.setText(f"⚠ {game} 정지" + (f" ~{ban.until[5:10]}" if ban.until else ""))
                    _color(tile.sub, "danger")
                else:
                    tile.sub.setText(ch.lj if ch else f"[{acc.provider}] {acc.login_id}")
                    _color(tile.sub, "muted")
                tile.setToolTip(f"{i}자리" + (" (A 로그인)" if i == 1 else " (B 로그인)" if i == 2 else "")
                                + f"\n[{acc.provider}] {acc.login_id} ({acc.owner or '명의자 없음'})"
                                + (f"\n{game} 대표: {ch.text()}" if ch else "")
                                + (f"\n⚠ {acc.ban_note(game)} — 용도(게임)를 바꿔 주세요" if banned else "")
                                + "\n이미지를 누르면 이미지 넣기·바꾸기")

            if s.get("busy"):
                card.now.setText("▶ " + (s.get("job") or "작업 중"))
                _color(card.now, "accent_text")
            else:
                card.now.setText(s.get("last") or ("대기" if ag and ag.online else " "))
                _color(card.now, "ink2")
            card.now.setToolTip(s.get("last", ""))

            last = (tab.commands.get(pc.id) or [None])[0]
            if last:
                from .agents import kind_label   # 순환 import 피하기
                st = COMMAND_STATUS.get(last["status"], "")
                what = f"{kind_label(last['kind'], last.get('arg', ''))} · {st}"
                res = (last.get("result", "") or "").strip()
                card.last.setText("마지막: " + what + (f" · {res}" if res else ""))
                card.last.setToolTip(f"{last['created_at']} {last.get('created_name', '')}\n{what}"
                                     + (f"\n{res}" if res else ""))
                _color(card.last, "danger" if last["status"] == "failed" else "muted")
            else:
                card.last.setText("마지막: 보낸 명령 없음")
                card.last.setToolTip("")
                _color(card.last, "faint")
            card.set_checked(pc.id in tab.checked and self.mode != "schedule")   # 시간표만 보기에서는 체크 표시 안 함
            card.set_current(pc.id == tab.current_pc)
        self._reserve()
        return counts


def _ago_short(sec) -> str:
    if sec is None:
        return "연락 없음"
    sec = int(sec)
    if sec < 60:
        return f"{sec}초 전"
    if sec < 3600:
        return f"{sec // 60}분 전"
    if sec < 86400:
        return f"{sec // 3600}시간 전"
    return f"{sec // 86400}일 전"
