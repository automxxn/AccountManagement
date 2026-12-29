"""게임으로 로그인: 컴퓨터마다 자리 용도가 그 게임인 자리를 찾아서 보낸다 (컴퓨터마다 자리 번호가 달라도 됨).

한 컴퓨터에 같은 게임 자리가 둘 이상이면 어느 계정으로 할지 물어본다. 짐작해서 보내지 않는다.
"""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter
from PySide6.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QGridLayout, QLabel, QMenu, QScrollArea, QVBoxLayout, QWidget

from .common import T, game_colors, muted, px, wheel_only_when_focused


def game_slots(pc, game: str) -> list[int]:
    """그 컴퓨터에서 용도가 game이고 계정이 들어 있는 자리 번호들."""
    return [i for i, (aid, use) in enumerate(zip(pc.slots, pc.uses), start=1) if aid and use == game]


def slot_text(pc, slot: int, game: str, accs: dict) -> str:
    """'3자리 · 닉네임 · [넥슨] 아이디' (정지면 ⚠)"""
    acc = accs.get(pc.slots[slot - 1])
    if acc is None:
        return f"{slot}자리 · 볼 수 없는 계정"
    ch = acc.main(game)
    ban = acc.ban(game)
    return " · ".join([f"{slot}자리"] + ([ch.nickname] if ch and ch.nickname else []) + [f"[{acc.provider}] {acc.login_id}"]) \
        + (f"  ⚠ {game} 정지" if ban.active() else "")


def slot_marks(pcs: list, slot: int) -> list[tuple[str, str]]:
    """자리 줄 오른쪽 표시 [(글, 게임)]. 게임 '' = 미정(테두리만), '-' = 흐린 글. 여러 대면 게임마다 몇 대인지."""
    count: dict[str, int] = {}
    for p in pcs:
        if slot <= len(p.slots):
            key = (p.uses[slot - 1] if slot <= len(p.uses) else "") if p.slots[slot - 1] else "-"
            count[key] = count.get(key, 0) + 1
    many = len(pcs) > 1
    out = []
    for g, n in sorted(count.items(), key=lambda x: (x[0] in ("-", ""), -x[1])):
        name = "비어 있음" if g == "-" else g or "미정"
        out.append((f"{name} {n}" if many else name, g))
    return out


class LoginMenu(QMenu):
    """로그인 메뉴: 게임은 그 게임 색 꼬리표로, 자리 줄은 오른쪽 끝에 그 자리의 게임을 보여 줌.
    누르기·키보드는 보통 메뉴 그대로이고 그림만 덧그린다."""

    def clear(self) -> None:
        super().clear()
        self.rows: dict = {}      # 항목 → (게임 or None, 오른쪽 표시 [(글, 게임)])

    def add_game(self, game: str, note: str, slot) -> object:
        a = self.addAction(f"{game} 로그인", slot)
        self.rows[a] = (game, [(note, "-")] if note else [])
        return a

    def add_slot(self, text: str, marks: list, slot) -> object:
        a = self.addAction(text, slot)
        self.rows[a] = (None, marks)
        return a

    def _pill_font(self) -> QFont:
        f = QFont(self.font())
        f.setPixelSize(px(12))
        f.setBold(True)
        return f

    def _pill_w(self, text: str) -> int:
        return QFontMetrics(self._pill_font()).horizontalAdvance(text) + px(16)

    def _game_w(self) -> int:
        return max((self._pill_w(g) for g, _m in self.rows.values() if g), default=0)

    def fit(self) -> None:
        """꼬리표까지 들어갈 폭 확보 (항목을 다 넣은 뒤에)."""
        self.ensurePolished()
        fm = self.fontMetrics()
        need = 0
        for a, (game, marks) in self.rows.items():
            left = self._game_w() + px(8) + fm.horizontalAdvance("로그인") if game else fm.horizontalAdvance(a.text())
            need = max(need, left + px(24) + sum(self._mark_w(t, g) + px(5) for t, g in marks))
        self.setMinimumWidth(need + 2 * px(16) + 12)

    def _mark_w(self, text: str, game: str) -> int:
        return self.fontMetrics().horizontalAdvance(text) if game == "-" else self._pill_w(text)

    def _pill(self, p: QPainter, x: float, cy: float, w: float, text: str, game: str) -> None:
        h = px(20)
        r = QRectF(x + 0.5, cy - h / 2 + 0.5, w - 1, h - 1)
        if game:
            bg, fg = game_colors(game)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(bg))
        else:
            fg = T("muted")
            p.setPen(QColor(T("input_border")))
            p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(r, h / 2, h / 2)
        p.setPen(QColor(fg))
        p.setFont(self._pill_font())
        p.drawText(r, Qt.AlignCenter, text)

    def paintEvent(self, e) -> None:
        super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        pad = px(16)
        for a, (game, marks) in self.rows.items():
            r = QRectF(self.actionGeometry(a))
            cy = r.center().y()
            if game:       # 글자 대신 [게임 색 꼬리표] 로그인
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(T("surface")))
                p.drawRect(r)
                if a is self.activeAction() and a.isEnabled():
                    p.setBrush(QColor(T("accent_soft")))
                    p.drawRoundedRect(r, 6, 6)
                p.setOpacity(1.0 if a.isEnabled() else 0.4)
                w = self._game_w()
                self._pill(p, r.left() + pad, cy, w, game, game)
                p.setFont(self.font())
                p.setPen(QColor(T("ink")))
                p.drawText(r.adjusted(pad + w + px(8), 0, 0, 0), Qt.AlignLeft | Qt.AlignVCenter, "로그인")
            x = r.right() - pad
            for text, g in reversed(marks):
                w = self._mark_w(text, g)
                x -= w
                if g == "-":
                    p.setFont(self.font())
                    p.setPen(QColor(T("muted")))
                    p.drawText(QRectF(x, r.top(), w + 1, r.height()), Qt.AlignLeft | Qt.AlignVCenter, text)
                else:
                    self._pill(p, x, cy, w, text, g)
                x -= px(5)
            p.setOpacity(1.0)
        p.end()


class GameLoginDialog(QDialog):
    """보내기 전 확인: 컴퓨터마다 어느 자리로 로그인하는지. 같은 게임이 둘 이상인 컴퓨터는 골라야 보낼 수 있다."""

    def __init__(self, what: str, game: str, found: list, missing: list[str], accs: dict, parent=None):
        """found = [(pc, [자리 번호…])]"""
        super().__init__(parent)
        self.setWindowTitle(f"{game} {what}")
        self.found = found
        self.boxes: dict[int, QComboBox] = {}
        # 겹치는 컴퓨터를 맨 위로
        rows = sorted(found, key=lambda x: len(x[1]) < 2)
        lay = QVBoxLayout(self)
        lay.setSpacing(px(10))
        lay.addWidget(QLabel(f"컴퓨터마다 <b>{game}</b> 계정으로 로그인해요."))
        dup = sum(len(s) > 1 for _p, s in found)
        if dup:
            w = QLabel(f"⚠ {dup}대에 {game} 계정이 둘 이상 있어요. 어느 계정으로 할지 골라 주세요.")
            w.setStyleSheet(f"color:{T('warn')}; font-weight:bold;")
            w.setWordWrap(True)
            lay.addWidget(w)
        host = QWidget()
        host.setObjectName("scrollHost")
        grid = QGridLayout(host)
        grid.setContentsMargins(0, 0, px(8), 0)
        grid.setHorizontalSpacing(px(16))
        grid.setVerticalSpacing(px(6))
        grid.setColumnStretch(1, 1)
        for r, (pc, slots) in enumerate(rows):
            grid.addWidget(QLabel(f"{pc.no}. {pc.name}"), r, 0)
            if len(slots) == 1:
                grid.addWidget(QLabel(slot_text(pc, slots[0], game, accs)), r, 1)
                continue
            box = QComboBox()
            box.addItem("어느 계정으로 할까요?", None)
            for s in slots:
                box.addItem(slot_text(pc, s, game, accs), s)
            box.addItem("이 컴퓨터는 빼기", 0)
            box.currentIndexChanged.connect(self._sync)
            wheel_only_when_focused(box)
            self.boxes[pc.id] = box
            grid.addWidget(box, r, 1)
        grid.setRowStretch(len(rows), 1)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        area.setWidget(host)
        area.setMinimumHeight(min(px(420), host.sizeHint().height() + px(12)))
        area.setMinimumWidth(min(px(720), max(px(420), host.sizeHint().width() + px(30))))
        lay.addWidget(area, 1)
        if missing:
            more = f"\n… 외 {len(missing) - 10}대" if len(missing) > 10 else ""
            lay.addWidget(muted("못 보내는 컴퓨터:\n" + "\n".join(missing[:10]) + more))
        btns = QDialogButtonBox()
        self.ok_btn = btns.addButton("로그인", QDialogButtonBox.AcceptRole)
        btns.addButton("취소", QDialogButtonBox.RejectRole)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)
        self._sync()

    def picked(self) -> dict[int, int]:
        """컴퓨터 id → 자리 번호 (빼기로 한 컴퓨터는 없음)"""
        out = {}
        for pc, slots in self.found:
            s = self.boxes[pc.id].currentData() if pc.id in self.boxes else slots[0]
            if s:
                out[pc.id] = s
        return out

    def _sync(self, *_a) -> None:
        left = sum(b.currentData() is None for b in self.boxes.values())
        n = len(self.picked())
        self.ok_btn.setEnabled(not left and n > 0)
        self.ok_btn.setText(f"{left}대를 먼저 골라 주세요" if left else f"{n}대 로그인")
