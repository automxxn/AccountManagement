"""PC 조종 → [바탕화면 만들기]: 검은 단색 바탕 위·가운데·아래에 PC 번호와 IP.

그림은 각 PC의 실행기가 그 PC 화면 크기로 직접 만들어 바탕화면으로 정한다 (명령 set_wallpaper, arg = "번호|IP").
여기서는 같은 비율로 미리보기만 그린다 — 실행기 LDCloudLauncher.cs 의 Wallpaper 클래스와 맞춰 둘 것.
"""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPixmap
from PySide6.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QVBoxLayout

from .common import muted, px

# 실행기와 같은 비율 (화면 높이 기준)
BIG = 0.085      # "PC 번호" 글자 크기
SMALL = 0.042    # "IP …" 글자 크기
GAP = 0.005      # 두 줄 사이
TOP = 0.04       # 위 묶음: 화면 위에서
BOTTOM = 0.09    # 아래 묶음: 화면 아래에서 (작업 표시줄 피함)


def pc_label(pc) -> str:
    return f"{pc.no:02d}" if isinstance(pc.no, int) else str(pc.no)


def wallpaper_arg(pc, ip: str) -> str:
    return f"{pc_label(pc)}|{ip or ''}"


def render(w: int, h: int, no: str, ip: str) -> QPixmap:
    pm = QPixmap(w, h)
    pm.fill(QColor("#000000"))
    p = QPainter(pm)
    p.setRenderHint(QPainter.TextAntialiasing)
    big = QFont("Segoe UI")
    big.setPixelSize(max(1, round(h * BIG)))
    big.setBold(True)
    small = QFont("Segoe UI")
    small.setPixelSize(max(1, round(h * SMALL)))
    a, b = f"PC {no}", (f"IP {ip}" if ip else "IP 모름")
    ha, hb = QFontMetricsF(big).height(), QFontMetricsF(small).height()
    gap = h * GAP
    block = ha + gap + hb
    for top in (h * TOP, (h - block) / 2, h - h * BOTTOM - block):
        p.setFont(big)
        p.setPen(QColor(235, 235, 235))
        p.drawText(QRectF(0, top, w, ha), int(Qt.AlignHCenter | Qt.AlignVCenter), a)
        p.setFont(small)
        p.setPen(QColor(170, 170, 170))
        p.drawText(QRectF(0, top + ha + gap, w, hb), int(Qt.AlignHCenter | Qt.AlignVCenter), b)
    p.end()
    return pm


class WallpaperDialog(QDialog):
    """보낼 컴퓨터마다 미리보기를 보고 [N대에 적용]. targets = [(pc, ip)]"""

    def __init__(self, targets: list, skipped: list[str], parent=None):
        super().__init__(parent)
        self.setWindowTitle("바탕화면 만들기")
        self.targets = targets
        lay = QVBoxLayout(self)
        lay.setSpacing(px(10))
        lay.addWidget(QLabel(f"<b>{len(targets)}대</b>의 바탕화면을 검은 바탕 + PC 번호·IP(위·가운데·아래)로 바꿔요."))
        lay.addWidget(muted("각 PC의 실행기가 그 PC 화면 크기에 맞춰 그림을 만들고 바로 바탕화면으로 정해요.\n"
                            "IP는 실행기가 지금 아는 공인 IP를 써요 (모르면 'IP 모름'). LD 작업 중이어도 괜찮아요."))
        row = QHBoxLayout()
        row.addWidget(muted("미리보기"))
        self.pick = QComboBox()
        for pc, ip in targets:
            self.pick.addItem(f"{pc.no}. {pc.name}  ·  {ip or 'IP 모름'}")
        self.pick.currentIndexChanged.connect(self._show)
        row.addWidget(self.pick, 1)
        lay.addLayout(row)
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setStyleSheet("border: 1px solid #444;")
        lay.addWidget(self.preview)
        if skipped:
            lay.addWidget(muted("못 보내는 컴퓨터:\n" + "\n".join(skipped[:10])
                                + (f"\n… 외 {len(skipped) - 10}대" if len(skipped) > 10 else "")))
        btns = QDialogButtonBox()
        self.ok_btn = btns.addButton(f"{len(targets)}대에 적용", QDialogButtonBox.AcceptRole)
        btns.addButton("취소", QDialogButtonBox.RejectRole)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)
        self._show(0)

    def _show(self, i: int) -> None:
        if not 0 <= i < len(self.targets):
            return
        pc, ip = self.targets[i]
        w = px(560)
        pm = render(1920, 1080, pc_label(pc), ip)
        self.preview.setPixmap(pm.scaledToWidth(w, Qt.SmoothTransformation))
