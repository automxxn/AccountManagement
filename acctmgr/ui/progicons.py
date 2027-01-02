"""PC 조종 버튼 묶음의 작은 아이콘: 각 프로그램의 실제 아이콘 모양과 색을 본떠 간단히 그린 것 (SVG).

- ld    : LD CLOUD (주황 둥근 네모 + 흰 구름)
- amp   : AMP (빨간 번개)
- map   : MAP (실제 아이콘이 없는 기본 프로그램 모양 → 파란 창)
- msi   : MSI (청록 막대 그래프 창)
- mem   : Mem Reduct (초록 메모리 카드)
- agent : 우리 실행기 (남색 네모 + 청록 화살표 + 재생)
- pc / settings / link : 보낼 컴퓨터, 실행기 설정, 연결 관리 (회색 선 그림)
"""
from __future__ import annotations

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QSize
from PySide6.QtGui import QImageReader, QPixmap
from PySide6.QtWidgets import QApplication

# 묶음 테두리·제목에 살짝 쓰는 색 (아이콘의 대표색)
TONES = {"ld": "#FF9A1F", "amp": "#F0325A", "map": "#2F80ED", "msi": "#0EA5A0", "mem": "#22A447", "agent": "#2EC4C4", "msw": "#8B5CF6"}

_GRAY = "#8C96A8"

SVG = {
    "ld": '<rect x="1.5" y="1.5" width="21" height="21" rx="5.5" fill="#FF9A1F"/>'
          '<path d="M7.2 17.2h9.6a3.4 3.4 0 0 0 .5-6.8 4.9 4.9 0 0 0-9.4-1.1 3.9 3.9 0 0 0-.7 7.9z" fill="#FFFFFF"/>'
          '<path d="M15.6 3.6l-1.9 2.6h1.6l-1.2 2.2 2.9-3h-1.6l1-1.8z" fill="#FFFFFF"/>',
    "amp": '<path d="M14.2 1.8L4.6 13.6h6.3l-1.8 8.6 10.3-12.6h-6.4l1.2-7.8z" fill="#F0325A"/>'
           '<path d="M14.2 1.8L4.6 13.6h3.2L14.2 1.8z" fill="#FF7A93"/>',
    "map": '<rect x="2.5" y="3.5" width="19" height="17" rx="2" fill="#F3F5F8" stroke="#7A8699" stroke-width="1.2"/>'
           '<path d="M2.5 7h19" stroke="#7A8699" stroke-width="1.2"/>'
           '<rect x="9.5" y="9" width="9.5" height="9" rx="0.8" fill="#1E7BE0"/>'
           '<path d="M5 10h3M5 12.5h3M5 15h3" stroke="#9AA5B5" stroke-width="1.2" stroke-linecap="round"/>',
    "msi": '<rect x="1.5" y="1.5" width="21" height="21" rx="5.5" fill="#0EA5A0"/>'
           '<path d="M7 16.5v-4M12 16.5v-9M17 16.5v-6" stroke="#FFFFFF" stroke-width="2.4" stroke-linecap="round"/>',
    "mem": '<rect x="1.5" y="5.5" width="21" height="11" rx="1.5" fill="#22A447"/>'
           '<rect x="4" y="7.5" width="6" height="6.5" rx="0.8" fill="#E4ECE6" stroke="#1E6B35" stroke-width="0.8"/>'
           '<rect x="13" y="7.5" width="6" height="6.5" rx="0.8" fill="#E4ECE6" stroke="#1E6B35" stroke-width="0.8"/>'
           '<path d="M3.5 16.5v2.2M6 16.5v2.2M8.5 16.5v2.2M11 16.5v2.2M13.5 16.5v2.2M16 16.5v2.2M18.5 16.5v2.2M21 16.5v2.2" '
           'stroke="#F2C230" stroke-width="1.3"/>',
    "msw": '<rect x="1.5" y="1.5" width="21" height="21" rx="5.5" fill="#8B5CF6"/>'
           '<path d="M9 7.6l7.4 4.4L9 16.4z" fill="#FFFFFF"/>',
    "agent": '<defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1">'
             '<stop offset="0" stop-color="#3646A8"/><stop offset="1" stop-color="#1E2A72"/></linearGradient></defs>'
             '<rect x="1.5" y="1.5" width="21" height="21" rx="5.5" fill="url(#g)"/>'
             '<path d="M17.4 8.6A6.2 6.2 0 1 0 18.2 12" fill="none" stroke="#3DD6D0" stroke-width="2.1" stroke-linecap="round"/>'
             '<path d="M18.9 5.6l-.6 4.3-4.1-1.3z" fill="#3DD6D0"/>'
             '<path d="M10.4 9.2l4.6 2.8-4.6 2.8z" fill="#FFFFFF"/>',
    "pc": f'<rect x="2.5" y="3.5" width="19" height="13" rx="2" fill="none" stroke="{_GRAY}" stroke-width="1.7"/>'
          f'<path d="M9 20.5h6M12 16.5v4" stroke="{_GRAY}" stroke-width="1.7" stroke-linecap="round"/>'
          f'<path d="M8.5 10.2l2.4 2.3 4.6-4.8" fill="none" stroke="{_GRAY}" stroke-width="1.7" '
          'stroke-linecap="round" stroke-linejoin="round"/>',
    "settings": f'<g fill="{_GRAY}">'
                + "".join(f'<rect x="10.6" y="1.8" width="2.8" height="4.2" rx="0.7" transform="rotate({a} 12 12)"/>'
                          for a in range(0, 360, 45))
                + f'</g><circle cx="12" cy="12" r="6.1" fill="none" stroke="{_GRAY}" stroke-width="3.2"/>',
    "link": f'<g fill="none" stroke="{_GRAY}" stroke-width="1.9">'
            '<rect x="1.8" y="8.4" width="11.5" height="7.2" rx="3.6" transform="rotate(-45 7.55 12)"/>'
            '<rect x="10.7" y="8.4" width="11.5" height="7.2" rx="3.6" transform="rotate(-45 16.45 12)"/></g>',
}

_cache: dict[tuple[str, int], QPixmap] = {}


def pixmap(key: str, size: int) -> QPixmap:
    """그 아이콘을 size px로 (화면 배율에 맞춰 선명하게). 없는 이름이면 빈 그림."""
    ratio = QApplication.primaryScreen().devicePixelRatio() if QApplication.primaryScreen() else 1.0
    k = (key, round(size * ratio))
    if k in _cache:
        return _cache[k]
    body = SVG.get(key)
    if body is None:
        return QPixmap()
    data = QByteArray(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">{body}</svg>'.encode())
    buf = QBuffer(data)
    buf.open(QIODevice.ReadOnly)
    r = QImageReader(buf, b"svg")
    r.setScaledSize(QSize(k[1], k[1]))
    img = r.read()
    pm = QPixmap.fromImage(img) if not img.isNull() else QPixmap()
    if not pm.isNull():
        pm.setDevicePixelRatio(ratio)
    _cache[k] = pm
    return pm
