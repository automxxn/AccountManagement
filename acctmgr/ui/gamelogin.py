"""게임으로 로그인: 컴퓨터마다 자리 용도가 그 게임인 자리를 찾아서 보낸다 (컴퓨터마다 자리 번호가 달라도 됨).

한 컴퓨터에 같은 게임 자리가 둘 이상이면 어느 계정으로 할지 물어본다. 짐작해서 보내지 않는다.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QGridLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from .common import T, muted, px, wheel_only_when_focused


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
