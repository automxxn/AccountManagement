"""공통 디자인: 테마(라이트/다크), 화면 배율, 스타일시트, 작은 부품들."""
from __future__ import annotations

from PySide6.QtCore import Property, QEasingCurve, QEvent, QObject, QPoint, QPropertyAnimation, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QPainter, QPalette, QPen, QPixmap
from PySide6.QtWidgets import (
    QGridLayout,
    QAbstractButton, QApplication, QFrame, QHBoxLayout, QLabel, QLayout, QMessageBox, QPushButton,
    QSizePolicy, QStyle,
    QStyledItemDelegate, QStyleOptionViewItem, QTableWidget, QToolTip, QVBoxLayout, QWidget,
)

from ..db import RepoError

# ---------------------------------------------------------------- 테마
THEMES = {
    "light": {
        "bg": "#F4F5F7", "surface": "#FFFFFF", "surface2": "#F7F8FA", "hover": "#F2F3F5", "pressed": "#E9EBEF",
        "line": "#E4E6EA", "grid": "#ECEEF1", "input_border": "#D0D5DD",
        "ink": "#1F2328", "ink2": "#3D4450", "muted": "#6B7280", "faint": "#9AA0A8",
        "accent": "#2563EB", "accent_hover": "#1D4ED8", "accent_text": "#0A45C2", "accent_soft": "#E8F0FE",
        "accent_soft2": "#F5F9FF", "accent_line": "#93B4F8", "disabled_accent": "#A9C0F5",
        "danger": "#B42318", "danger_soft": "#FEF3F2", "danger_line": "#F5B5B0",
        "success": "#1A7F37", "warn": "#B54708", "warn_soft": "#FFF4E5", "chip_on_bg": "#1F2328", "chip_on_fg": "#FFFFFF",
        "slot_empty": "#F9FAFB", "slot_empty_line": "#C4C9D1", "slot_locked": "#F3F4F6", "slotno_bg": "#EEF0F3",
        "scroll": "#C9CDD4", "scroll_hover": "#A9AFB8", "alt_row": "#FAFBFC", "header": "#F7F8FA",
        "header_ink": "#4B5563", "selection": "#C9DAFB",
        "table_bg": "#F1F3F6", "row_line": "#CDD2DA", "col_line": "#E0E3E8", "group_line": "#8E97A5", "gap": "#FFFFFF",
        "check_border": "#8E97A5",
        "badge": {"ban": ("#FDECEC", "#B42318"), "info": ("#EEEFF1", "#3D4450"),
                  "worker": ("#F3EEFE", "#6D28D9")},
        "status": {"사용가능": "#0A45C2", "사용중": "#1A7F37", "탈퇴": "#B42318", "정지": "#B42318", "인증불가": "#B54708"},
    },
    "dark": {
        "bg": "#15171B", "surface": "#1E2127", "surface2": "#23272E", "hover": "#2A2F37", "pressed": "#323842",
        "line": "#2E333B", "grid": "#2A2E35", "input_border": "#3A404A",
        "ink": "#D3D7DD", "ink2": "#B3B9C2", "muted": "#98A0AB", "faint": "#6E7681",
        "accent": "#3B82F6", "accent_hover": "#2563EB", "accent_text": "#6CC4FF", "accent_soft": "#1E2B45",
        "accent_soft2": "#1B2436", "accent_line": "#3B5A92", "disabled_accent": "#2C3E63",
        "danger": "#F87171", "danger_soft": "#3A1F22", "danger_line": "#7F3A3A",
        "success": "#4ADE80", "warn": "#FDB022", "warn_soft": "#2B2519", "chip_on_bg": "#D3D7DD", "chip_on_fg": "#15171B",
        "slot_empty": "#1A1D22", "slot_empty_line": "#3F4650", "slot_locked": "#22262C", "slotno_bg": "#2E333B",
        "scroll": "#3A404A", "scroll_hover": "#4C535E", "alt_row": "#22252B", "header": "#23272E",
        "header_ink": "#B4BBC4", "selection": "#2C4A80",
        "table_bg": "#181B20", "row_line": "#3A404A", "col_line": "#272B32", "group_line": "#5E6878", "gap": "#0F1114",
        "check_border": "#8B94A1",
        "badge": {"ban": ("#3A1F22", "#F87171"), "info": ("#2A2F37", "#C3C8CF"),
                  "worker": ("#2E2546", "#C4B5FD")},
        "status": {"사용가능": "#6CC4FF", "사용중": "#4ADE80", "탈퇴": "#F87171", "정지": "#F87171", "인증불가": "#FDB022"},
    },
}

_state = {"theme": "light", "scale": 1.0}
ZOOM_MIN, ZOOM_MAX, ZOOM_STEP = 0.7, 1.6, 0.1


def T(key: str) -> str:
    """지금 테마의 색."""
    return THEMES[_state["theme"]][key]


def theme() -> str:
    return _state["theme"]


def scale() -> float:
    return _state["scale"]


def px(n: float) -> int:
    """배율을 적용한 픽셀 크기."""
    return max(1, round(n * _state["scale"]))


# 용도(게임) 표시 색 (바탕, 글자). 아래 게임들은 고정, 나머지 게임은 이름으로 남은 색 중 하나를 고른다
# (순서를 바꿔도 색이 안 바뀌게).
GAME_COLORS = {
    "light": {"메랜": ("#C2410C", "#FFFFFF"), "플래닛": ("#6D28D9", "#FFFFFF"), "어스": ("#0F766E", "#FFFFFF"),
              "바람": ("#BE185D", "#FFFFFF"), "아르테일": ("#0369A1", "#FFFFFF"),
              "메이플시티": ("#15803D", "#FFFFFF"), "메이플리메이크": ("#B91C1C", "#FFFFFF")},
    "dark": {"메랜": ("#FF9F43", "#1B1206"), "플래닛": ("#B794FF", "#160B2E"), "어스": ("#2DD4BF", "#04211E"),
             "바람": ("#FF7EB6", "#2B0717"), "아르테일": ("#7DD3FC", "#062033"),
             "메이플시티": ("#4ADE80", "#052E13"), "메이플리메이크": ("#F87171", "#2A0606")},
}
MORE_COLORS = {
    "light": [("#854D0E", "#FFFFFF"), ("#4D7C0F", "#FFFFFF"), ("#475569", "#FFFFFF")],
    "dark": [("#FFE14D", "#221C00"), ("#BEF264", "#16210A"), ("#CBD5E1", "#0F172A")],
}


def game_colors(game: str) -> tuple[str, str]:
    """그 게임의 (바탕색, 글자색)."""
    fixed = GAME_COLORS[_state["theme"]]
    if game in fixed:
        return fixed[game]
    more = MORE_COLORS[_state["theme"]]
    return more[sum(game.encode("utf-8")) % len(more)]


def status_color(status: str) -> str:
    return THEMES[_state["theme"]]["status"].get(status, T("muted"))


def _icon(name: str, svg: str) -> str:
    """스타일시트에 쓸 작은 그림 파일을 만들어 두고 경로를 돌려준다 (스타일시트는 파일 경로만 받음)."""
    import os
    from pathlib import Path
    d = Path(os.environ.get("APPDATA") or str(Path.home())) / "AccountManagement" / "ui"
    d.mkdir(parents=True, exist_ok=True)
    f = d / f"{name}.svg"
    if not f.exists() or f.read_text(encoding="utf-8") != svg:
        f.write_text(svg, encoding="utf-8")
    return str(f).replace(chr(92), "/")


def _check_icon() -> str:
    return _icon("check", '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16">'
                          '<path d="M3.5 8.5l3 3 6-7" fill="none" stroke="#FFFFFF" stroke-width="2.2" '
                          'stroke-linecap="round" stroke-linejoin="round"/></svg>')


def _chevron_icon(color: str) -> str:
    return _icon("chevron_" + color.strip("#"), '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16">'
                 f'<path d="M4 6l4 4 4-4" fill="none" stroke="{color}" stroke-width="1.8" '
                 'stroke-linecap="round" stroke-linejoin="round"/></svg>')


def _chevron_up_icon(color: str) -> str:
    return _icon("chevron_up_" + color.strip("#"), '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16">'
                 f'<path d="M4 10l4-4 4 4" fill="none" stroke="{color}" stroke-width="1.8" '
                 'stroke-linecap="round" stroke-linejoin="round"/></svg>')


def _calendar_icon(color: str) -> str:
    return _icon("calendar_" + color.strip("#"), '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16">'
                 f'<rect x="2" y="3" width="12" height="11" rx="2" fill="none" stroke="{color}" stroke-width="1.5"/>'
                 f'<path d="M2 6.5h12M5 1.5v3M11 1.5v3" stroke="{color}" stroke-width="1.5" stroke-linecap="round"/>'
                 f'<rect x="4.5" y="8.5" width="2" height="2" fill="{color}"/>'
                 f'<rect x="9" y="8.5" width="2" height="2" fill="{color}"/></svg>')


def _tone_rules() -> str:
    """PC 조종 버튼 묶음: 프로그램 아이콘의 대표색으로 테두리·바탕·제목을 살짝 물들인다."""
    from PySide6.QtGui import QColor
    from .progicons import TONES
    dark = _state["theme"] == "dark"
    out = []
    for name, hexc in TONES.items():
        q = QColor(hexc)
        r, g, b = q.red(), q.green(), q.blue()
        mix = (lambda v: round(v + (255 - v) * 0.3)) if dark else (lambda v: round(v * 0.62))
        title = QColor(mix(r), mix(g), mix(b)).name()
        out.append(f'QFrame#cmdBlock[tone="{name}"] {{ border-color: rgba({r},{g},{b},{0.55 if dark else 0.6}); '
                   f'background: rgba({r},{g},{b},{0.08 if dark else 0.06}); }}')
        out.append(f'QFrame#cmdBlock[tone="{name}"] QLabel#cmdTitle {{ color: {title}; }}')
    return "\n".join(out)


def build_style() -> str:
    c = THEMES[_state["theme"]]
    p = px
    check = _check_icon()
    chevron = _chevron_icon(c["muted"])
    chevron_up = _chevron_up_icon(c["muted"])
    calendar = _calendar_icon(c["muted"])
    return f"""
QWidget {{ font-family: "Malgun Gothic"; font-size: {p(14)}px; color: {c['ink']}; }}
QMainWindow, QWidget#page, QDialog {{ background: {c['bg']}; }}
QToolTip {{ background: {c['ink']}; color: {c['bg']}; border: none; padding: 4px 8px; }}

QFrame#sidebar {{ background: {c['surface']}; border-right: 1px solid {c['line']}; }}
QLabel#appTitle {{ font-size: {p(17)}px; font-weight: bold; }}
QLabel#appVersion {{ color: {c['muted']}; font-size: {p(12)}px; }}
QListWidget#nav {{ border: none; background: transparent; outline: 0; }}
QListWidget#nav::item {{ padding: {p(10)}px {p(12)}px; margin: 1px 0; border-radius: 8px; color: {c['ink2']}; }}
QListWidget#nav::item:selected {{ background: {c['accent_soft']}; color: {c['accent_text']}; font-weight: bold; }}
QListWidget#nav::item:hover:!selected {{ background: {c['hover']}; }}
QFrame#userBox, QFrame#prefBox {{ background: {c['surface2']}; border: 1px solid {c['line']}; border-radius: 10px; }}

QLabel#pageTitle {{ font-size: {p(22)}px; font-weight: bold; }}
QLabel#pageSub {{ color: {c['muted']}; }}
QLabel#sectionTitle {{ color: {c['muted']}; font-size: {p(13)}px; font-weight: bold; padding-top: 6px; }}
QLabel#muted {{ color: {c['muted']}; font-size: {p(13)}px; }}
QLabel#faint {{ color: {c['faint']}; font-size: {p(13)}px; }}
QLabel#help {{ color: {c['ink2']}; }}
QLabel#title {{ font-size: {p(16)}px; font-weight: bold; }}
QLabel#hintBox {{ background: {c['surface']}; border: 1px solid {c['line']}; border-radius: 10px;
    padding: {p(12)}px {p(14)}px; color: {c['ink2']}; }}
QLabel#emptyText {{ color: {c['muted']}; font-size: {p(15)}px; padding: {p(40)}px; }}

QPushButton, QToolButton {{ background: {c['surface']}; border: 1px solid {c['input_border']}; border-radius: 7px;
    padding: {p(6)}px {p(12)}px; color: {c['ink']}; }}
QPushButton:hover, QToolButton:hover {{ background: {c['hover']}; }}
QPushButton:pressed {{ background: {c['pressed']}; }}
QPushButton:disabled {{ color: {c['faint']}; background: {c['surface2']}; border-color: {c['line']}; }}
QPushButton#primary {{ background: {c['accent']}; border-color: {c['accent']}; color: white; font-weight: bold; }}
QPushButton#primary:hover {{ background: {c['accent_hover']}; }}
QPushButton#primary:disabled {{ background: {c['disabled_accent']}; border-color: {c['disabled_accent']}; color: #E8EEFB; }}
QPushButton#danger {{ color: {c['danger']}; }}
QPushButton#danger:hover {{ background: {c['danger_soft']}; border-color: {c['danger_line']}; }}
QPushButton#ghost {{ border: none; background: transparent; color: {c['muted']}; padding: {p(4)}px {p(8)}px; }}
QPushButton#ghost:hover {{ background: {c['hover']}; color: {c['ink']}; }}
QPushButton#chip {{ border-radius: {p(15)}px; padding: {p(5)}px {p(14)}px; color: {c['ink2']}; }}
QPushButton#chip:checked {{ background: {c['chip_on_bg']}; border-color: {c['chip_on_bg']}; color: {c['chip_on_fg']}; font-weight: bold; }}
QPushButton#zoom {{ padding: {p(2)}px {p(8)}px; min-width: {p(22)}px; }}
QToolButton::menu-indicator {{ image: none; }}

QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QDateTimeEdit, QPlainTextEdit {{
    background: {c['surface']}; border: 1px solid {c['input_border']}; border-radius: 7px; padding: {p(6)}px {p(8)}px;
    color: {c['ink']}; selection-background-color: {c['selection']}; selection-color: {c['ink']}; }}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QDateTimeEdit:focus, QPlainTextEdit:focus {{ border: 1px solid {c['accent']}; }}
QLineEdit:disabled, QDateTimeEdit:disabled {{ background: {c['surface2']}; color: {c['faint']}; }}
QComboBox::drop-down, QDateTimeEdit::drop-down {{ border: none; width: {p(26)}px; }}
QComboBox::down-arrow {{ image: url({chevron}); width: {p(12)}px; height: {p(12)}px; }}
QSpinBox, QDoubleSpinBox {{ padding: {p(2)}px {p(6)}px; padding-right: {p(26)}px; min-height: {p(30)}px; }}
QSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{ subcontrol-origin: border; width: {p(24)}px; border: none;
    border-left: 1px solid {c['input_border']}; background: transparent; }}
QSpinBox::up-button, QDoubleSpinBox::up-button {{ subcontrol-position: top right; border-top-right-radius: 7px; }}
QSpinBox::down-button, QDoubleSpinBox::down-button {{ subcontrol-position: bottom right; border-bottom-right-radius: 7px;
    border-top: 1px solid {c['input_border']}; }}
QSpinBox::up-button:hover, QSpinBox::down-button:hover, QDoubleSpinBox::up-button:hover, QDoubleSpinBox::down-button:hover {{ background: {c['hover']}; }}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{ image: url({chevron_up}); width: {p(10)}px; height: {p(10)}px; }}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{ image: url({chevron}); width: {p(10)}px; height: {p(10)}px; }}
QDateTimeEdit::down-arrow {{ image: url({calendar}); width: {p(16)}px; height: {p(16)}px; }}
QDateTimeEdit::down-arrow:disabled {{ image: none; }}
QCalendarWidget QWidget#qt_calendar_navigationbar {{ background: {c['surface2']}; }}
QCalendarWidget QToolButton {{ background: transparent; border: none; color: {c['ink']}; padding: {p(4)}px {p(8)}px;
    font-weight: bold; }}
QCalendarWidget QToolButton:hover {{ background: {c['hover']}; }}
QCalendarWidget QMenu {{ background: {c['surface']}; color: {c['ink']}; }}
QCalendarWidget QSpinBox {{ padding: 0 {p(4)}px; }}
QCalendarWidget QAbstractItemView {{ background: {c['surface']}; color: {c['ink']}; outline: 0;
    selection-background-color: {c['accent']}; selection-color: #FFFFFF; }}
QCalendarWidget QAbstractItemView:disabled {{ color: {c['faint']}; }}
QComboBox QAbstractItemView {{ border: 1px solid {c['line']}; background: {c['surface']}; color: {c['ink']};
    selection-background-color: {c['accent_soft']}; selection-color: {c['ink']}; }}
QCheckBox {{ spacing: {p(8)}px; }}
QCheckBox::indicator {{ width: {p(16)}px; height: {p(16)}px; border: 2px solid {c['check_border']}; border-radius: 4px;
    background: {c['surface']}; }}
QCheckBox::indicator:hover {{ border-color: {c['accent']}; }}
QCheckBox::indicator:checked {{ background: {c['accent']}; border-color: {c['accent']}; image: url({check}); }}
QCheckBox::indicator:disabled {{ background: {c['surface2']}; border-color: {c['line']}; }}
QCheckBox::indicator:checked:disabled {{ background: {c['disabled_accent']}; border-color: {c['disabled_accent']}; }}
QCheckBox#checkButton {{ background: {c['surface']}; border: 1px solid {c['input_border']}; border-radius: 7px;
    padding: {p(6)}px {p(12)}px; color: {c['ink']}; }}
QCheckBox#checkButton:hover {{ background: {c['hover']}; }}
QCheckBox#checkButton:checked {{ background: {c['accent_soft']}; border-color: {c['accent']}; color: {c['accent_text']};
    font-weight: bold; }}

QTableWidget {{ background: {c['table_bg']}; border: 1px solid {c['line']}; border-radius: 10px; gridline-color: {c['grid']};
    alternate-background-color: {c['table_bg']}; selection-background-color: {c['accent_soft']}; selection-color: {c['ink']};
    color: {c['ink']}; }}
QTableWidget QLineEdit {{ padding: 0 4px; border-radius: 0; }}
QHeaderView::section {{ background: {c['header']}; border: none; border-bottom: 1px solid {c['line']};
    border-right: 1px solid {c['grid']}; padding: {p(8)}px {p(14)}px; font-weight: bold; color: {c['header_ink']}; }}
QTableCornerButton::section {{ background: {c['header']}; border: none; }}

QFrame#card, QFrame#panel, QFrame#statCard {{ background: {c['surface']}; border: 1px solid {c['line']}; border-radius: 12px; }}
QLabel#statLabel {{ color: {c['muted']}; font-size: {p(13)}px; }}
QLabel#statValue {{ font-size: {p(24)}px; font-weight: bold; }}
QLabel#statValue[tone="accent"] {{ color: {c['accent_text']}; }}
QLabel#statValue[tone="success"] {{ color: {c['success']}; }}
QLabel#statValue[tone="danger"] {{ color: {c['danger']}; }}
QFrame#panelHead {{ border: none; border-bottom: 1px solid {c['line']}; }}
QFrame#vline {{ background: {c['line']}; max-width: 1px; min-width: 1px; border: none; }}
QFrame#cmdBlock {{ background: {c['surface']}; border: 1px solid {c['line']}; border-radius: 10px; }}
QFrame#cmdBlock[main="true"] {{ border-color: {c['accent_line']}; }}
QFrame#cmdBlock QFrame#vline {{ margin: {p(3)}px 0; }}
QFrame#cmdBlock QPushButton {{ padding: {p(6)}px {p(6)}px; }}
QLabel#cmdTitle {{ font-weight: bold; font-size: {p(13)}px; }}
QFrame#cmdBlock[main="true"] QLabel#cmdTitle {{ color: {c['accent_text']}; }}
{_tone_rules()}
QPushButton#foldBtn {{ background: transparent; border: none; border-radius: 6px; padding: {p(3)}px {p(8)}px;
    font-weight: bold; color: {c['ink']}; text-align: left; }}
QPushButton#foldBtn:hover {{ background: {c['hover']}; }}
QFrame#foldLine {{ background: {c['line']}; border: none; }}

QFrame#pcRow {{ background: {c['surface']}; border: 1px solid {c['line']}; border-radius: 12px; }}
QFrame#pcRow[active="true"] {{ border: 1px solid {c['accent_line']}; }}
QLabel#pcNo {{ font-size: {p(18)}px; font-weight: bold; color: {c['accent_text']}; }}
QFrame#pcCard {{ background: {c['surface']}; border: 1px solid {c['line']}; border-radius: 12px; }}
QFrame#pcCard:hover {{ border-color: {c['faint']}; }}
QFrame#pcCard[current="true"] {{ border-color: {c['accent_line']}; }}
QFrame#pcCard[sched="wait"], QFrame#pcCard[sched="done"], QFrame#pcCard[sched="none"],
QFrame#pcCard[sched="excluded"] {{ border: 2px solid {c['line']}; }}
QFrame#pcCard[sched="on"] {{ border: 2px solid {c['success']}; }}
QFrame#pcCard[sched="late"] {{ border: 2px solid {c['warn']}; }}
QFrame#taskPanel {{ background: {c['surface']}; border: 1px solid {c['line']}; border-radius: 12px; }}
QLabel#taskTitle {{ font-size: {p(16)}px; font-weight: bold; }}
QFrame#taskRow {{ border: none; border-bottom: 1px solid {c['grid']}; border-radius: 0; }}
QFrame#taskRow[late="true"] {{ background: {c['warn_soft']}; border-radius: 6px; }}
QPushButton#taskBtn {{ padding: 3px 10px; font-size: {p(12)}px; }}
QFrame#pcCard[off="true"] QLabel#cardName {{ color: {c['muted']}; }}
QFrame#pcCard[checked="true"] {{ border-color: {c['accent']}; background: {c['accent_soft']}; }}
QLabel#cardSched {{ font-size: {p(12)}px; }}
QFrame#cardSlot {{ background: {c['surface2']}; border: 1px solid {c['line']}; border-radius: 8px; }}
QFrame#pcCard[off="true"] QFrame#cardSlot {{ background: {c['slot_empty']}; }}
QFrame#cardLine {{ background: {c['line']}; border: none; }}
QLabel#cardNo {{ font-size: {p(15)}px; font-weight: bold; color: {c['accent_text']}; }}
QFrame#pcCard[off="true"] QLabel#cardNo {{ color: {c['muted']}; }}
QLabel#cardName {{ font-size: {p(14)}px; font-weight: bold; }}
QLabel#cardTag {{ color: {c['muted']}; font-size: {p(12)}px; font-weight: bold; }}
QLabel#cardAcc {{ font-size: {p(13)}px; }}
QLabel#cardSmall {{ font-size: {p(12)}px; }}
QPushButton#cardBtn {{ padding: {p(2)}px {p(8)}px; font-size: {p(13)}px; border-radius: 6px; }}
QLabel#pcName {{ font-size: {p(16)}px; font-weight: bold; }}
QFrame#slot {{ background: {c['surface']}; border: 1px solid {c['line']}; border-radius: 9px; }}
QFrame#slot:hover {{ border-color: {c['faint']}; }}
QFrame#slot[empty="true"] {{ background: {c['slot_empty']}; border: 1px dashed {c['slot_empty_line']}; }}
QFrame#slot[empty="true"]:hover {{ border-color: {c['accent']}; background: {c['accent_soft2']}; }}
QFrame#slot[locked="true"] {{ background: {c['slot_locked']}; border: 1px solid {c['line']}; }}
QFrame#slot[selected="true"] {{ border: 2px solid {c['accent']}; background: {c['accent_soft2']}; }}
QLabel#slotNo {{ background: {c['slotno_bg']}; color: {c['header_ink']}; border-radius: {p(9)}px; font-size: {p(12)}px;
    font-weight: bold; min-width: {p(18)}px; max-width: {p(18)}px; min-height: {p(18)}px; max-height: {p(18)}px;
    qproperty-alignment: AlignCenter; }}
QLabel#owner {{ font-size: {p(15)}px; font-weight: bold; }}
QLabel#slotHint {{ color: {c['accent_text']}; font-size: {p(14)}px; }}
QLabel#slotLocked {{ color: {c['muted']}; font-size: {p(14)}px; }}
QLabel#slotChars {{ font-size: {p(13)}px; }}
QLabel#slotChars[empty="true"] {{ color: {c['faint']}; }}
QListWidget#pickList {{ background: {c['surface']}; border: 1px solid {c['line']}; border-radius: 10px; outline: 0; color: {c['ink']}; }}
QListWidget#pickList::item {{ padding: {p(8)}px {p(10)}px; border-bottom: 1px solid {c['grid']}; }}
QListWidget#pickList::item:selected {{ background: {c['accent_soft']}; color: {c['ink']}; }}
QListWidget#pickList::item:hover:!selected {{ background: {c['hover']}; }}

QScrollArea {{ border: none; background: transparent; }}
QWidget#scrollHost {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: {p(10)}px; margin: 2px; }}
QScrollBar:horizontal {{ background: transparent; height: {p(10)}px; margin: 2px; }}
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {{ background: {c['scroll']}; border-radius: 4px; min-height: 30px; min-width: 30px; }}
QScrollBar::handle:vertical:hover, QScrollBar::handle:horizontal:hover {{ background: {c['scroll_hover']}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QStatusBar {{ background: {c['surface']}; border-top: 1px solid {c['line']}; color: {c['muted']}; }}
QMenu {{ background: {c['surface']}; border: 1px solid {c['line']}; border-radius: 8px; padding: 4px; color: {c['ink']}; }}
QMenu::item {{ padding: {p(7)}px {p(16)}px; border-radius: 6px; }}
QMenu::item:selected {{ background: {c['accent_soft']}; color: {c['ink']}; }}
QMenu::separator {{ height: 1px; background: {c['line']}; margin: 4px 6px; }}
QMessageBox, QInputDialog, QProgressDialog {{ background: {c['surface']}; }}
"""


def _palette() -> QPalette:
    c = THEMES[_state["theme"]]
    pal = QPalette()
    for role, key in ((QPalette.Window, "bg"), (QPalette.Base, "surface"), (QPalette.AlternateBase, "alt_row"),
                      (QPalette.Button, "surface"), (QPalette.WindowText, "ink"), (QPalette.Text, "ink"),
                      (QPalette.ButtonText, "ink"), (QPalette.ToolTipBase, "ink"), (QPalette.ToolTipText, "bg"),
                      (QPalette.Highlight, "accent"), (QPalette.PlaceholderText, "faint"), (QPalette.Mid, "line")):
        pal.setColor(role, QColor(c[key]))
    pal.setColor(QPalette.HighlightedText, QColor("#FFFFFF"))
    pal.setColor(QPalette.Disabled, QPalette.Text, QColor(c["faint"]))
    pal.setColor(QPalette.Disabled, QPalette.WindowText, QColor(c["faint"]))
    pal.setColor(QPalette.Disabled, QPalette.ButtonText, QColor(c["faint"]))
    return pal


def apply_appearance(theme_name: str | None = None, zoom: float | None = None) -> None:
    """테마/배율을 바꾸고 앱 전체 스타일을 다시 입힌다. 화면 내용은 호출한 쪽이 다시 그린다."""
    if theme_name in THEMES:
        _state["theme"] = theme_name
    if zoom is not None:
        _state["scale"] = round(min(ZOOM_MAX, max(ZOOM_MIN, zoom)), 2)
    app = QApplication.instance()
    if not app:
        return
    app.setPalette(_palette())
    app.setFont(QFont("Malgun Gothic", 10 * _state["scale"]))
    app.setStyleSheet(build_style())


# ---------------------------------------------------------------- 작은 부품
def badge(text: str, kind: str) -> QLabel:
    bg, fg = THEMES[_state["theme"]]["badge"].get(kind, THEMES[_state["theme"]]["badge"]["info"])
    lab = QLabel(text)
    lab.setStyleSheet(f"background:{bg}; color:{fg}; border-radius:5px; padding:{px(2)}px {px(7)}px; "
                      f"font-size:{px(12)}px; font-weight:bold;")
    lab.setAlignment(Qt.AlignCenter)
    return lab


def muted(text: str = "") -> QLabel:
    lab = QLabel(text)
    lab.setObjectName("muted")
    return lab


def label(text: str, name: str) -> QLabel:
    lab = QLabel(text)
    lab.setObjectName(name)
    return lab


def button(text: str, kind: str = "", slot=None, tip: str = "") -> QPushButton:
    b = QPushButton(text)
    if kind:
        b.setObjectName(kind)
    if slot:
        b.clicked.connect(slot)
    if tip:
        b.setToolTip(tip)
    b.setCursor(Qt.PointingHandCursor)
    return b


def vline() -> QFrame:
    f = QFrame()
    f.setObjectName("vline")
    return f


def page_header(title: str, subtitle: str = "", right: list[QWidget] | None = None) -> QWidget:
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    col = QVBoxLayout()
    col.setSpacing(2)
    col.addWidget(label(title, "pageTitle"))
    if subtitle:
        col.addWidget(label(subtitle, "pageSub"))
    lay.addLayout(col)
    lay.addStretch(1)
    for r in right or []:
        lay.addWidget(r, 0, Qt.AlignBottom)
    return w


class StatCard(QFrame):
    def __init__(self, title: str, tone: str = ""):
        super().__init__()
        self.setObjectName("statCard")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(2)
        lay.addWidget(label(title, "statLabel"))
        self.value = label("0", "statValue")
        self.value.setProperty("tone", tone)
        lay.addWidget(self.value)

    def set(self, n: int) -> None:
        self.value.setText(f"{n:,}")


class ToggleSwitch(QAbstractButton):
    """밀어서 켜고 끄는 스위치."""

    def __init__(self, checked: bool = False, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.PointingHandCursor)
        self._pos = 1.0 if checked else 0.0
        self._anim = QPropertyAnimation(self, b"knob", self)
        self._anim.setDuration(160)
        self._anim.setEasingCurve(QEasingCurve.InOutCubic)
        self.toggled.connect(self._start)

    def sizeHint(self) -> QSize:
        return QSize(px(42), px(24))

    def _start(self, on: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._pos)
        self._anim.setEndValue(1.0 if on else 0.0)
        self._anim.start()

    def _get(self) -> float:
        return self._pos

    def _set(self, v: float) -> None:
        self._pos = v
        self.update()

    knob = Property(float, _get, _set)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        off, on = QColor(T("input_border")), QColor(T("accent"))
        track = QColor(
            round(off.red() + (on.red() - off.red()) * self._pos),
            round(off.green() + (on.green() - off.green()) * self._pos),
            round(off.blue() + (on.blue() - off.blue()) * self._pos))
        p.setPen(Qt.NoPen)
        p.setBrush(track)
        p.drawRoundedRect(QRectF(0, 0, w, h), h / 2, h / 2)
        d = h - 6
        x = 3 + (w - d - 6) * self._pos
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(QRectF(x, 3, d, d))


USES_ROLE = Qt.UserRole + 5   # 용도 칸: 게임 이름 목록 ('' = 아직 안 정함)
BAN_USES_ROLE = Qt.UserRole + 6   # 용도 칸: 그 가운데 정지된 게임들 (경고 표시)
NO_USE = "미정"
WARN = "⚠"


def confirm_banned_game(parent, acc, game: str) -> bool:
    """정지 중인 게임을 용도로 고르면 한 번 물어본다. 정지가 아니면 그냥 True."""
    note = acc.ban_note(game) if (acc is not None and game) else ""
    if not note:
        return True
    box = QMessageBox(QMessageBox.Warning, "정지 중인 게임",
                      f"{acc.login_id} 계정은 {note}이에요.\n\n그래도 이 자리를 {game} 용도로 정할까요?",
                      QMessageBox.Yes | QMessageBox.No, parent)
    box.button(QMessageBox.Yes).setText(f"그래도 {game} 용도로")
    box.button(QMessageBox.No).setText("취소")
    box.setDefaultButton(QMessageBox.No)
    return box.exec() == QMessageBox.Yes


def game_icon(game: str) -> QIcon:
    """메뉴에 쓰는 게임 색 동그라미."""
    n = px(12)
    pm = QPixmap(n, n)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(game_colors(game)[0]))
    p.drawEllipse(0, 0, n, n)
    p.end()
    return QIcon(pm)


def use_chips(current: str, on_pick, taken: dict | None = None, banned: dict | None = None) -> QWidget:
    """용도(게임) 고르기 단추들. 고른 것은 그 게임 색으로 채워진다.
    taken: {게임: 못 고르는 이유}, banned: {게임: '메랜 정지 중 (~날짜)'} → ⚠ 표시 (고를 수는 있음)"""
    from ..models import GAMES
    w = QWidget()
    row = FlowLayout(w, spacing=px(6))
    for g in GAMES:
        why = (taken or {}).get(g)
        ban = (banned or {}).get(g)
        b = button(f"{WARN} {g}" if ban else g, "", None,
                   why or (f"{ban}\n고르면 정말 정할지 한 번 더 물어봐요" if ban else f"이 자리를 {g} 용도로 써요"))
        bg, fg = game_colors(g)
        on = g == current
        if why:
            b.setEnabled(False)
        else:
            edge = T("danger") if ban else bg
            b.setStyleSheet(f"QPushButton {{ border: 2px solid {edge}; border-radius: {px(8)}px; font-weight: bold; "
                            f"padding: {px(5)}px {px(14)}px; "
                            + (f"background: {bg}; color: {fg}; }}" if on else f"background: transparent; color: {bg}; }}"))
        b.setProperty("game", g)
        b.setProperty("on", on)
        b.clicked.connect(lambda _=False, g=g: on_pick(g))
        row.addWidget(b)
    return w


class GridDelegate(QStyledItemDelegate):
    """표 칸 그리기: 칸 안쪽 좌우 여백, 세로(열) 구분선은 가늘게, 가로(행) 구분선은 굵게."""

    PAD = 12  # 칸 안쪽 좌우 여백 (배율 적용 전)

    def helpEvent(self, event, view, option, index):
        """칸이 좁아 '…'로 줄어든 글은 마우스를 올리면 전체를 보여 준다 (칸에 따로 정한 설명이 없을 때)."""
        if event.type() == QEvent.ToolTip and not index.data(Qt.ToolTipRole) and not index.data(USES_ROLE):
            text = index.data(Qt.DisplayRole)
            if text:
                text = str(text)
                f = index.data(Qt.FontRole) or option.font
                need = max(QFontMetrics(f).horizontalAdvance(t) for t in text.splitlines()) + 2 * px(self.PAD)
                if need > option.rect.width():
                    QToolTip.showText(event.globalPos(), text, view)
                    return True
        return super().helpEvent(event, view, option, index)

    def sizeHint(self, option, index):
        s = super().sizeHint(option, index)
        uses = index.data(USES_ROLE)
        if uses:
            bad = index.data(BAN_USES_ROLE) or ()
            s.setWidth(sum(self._pill_width(option.font, self._pill_text(u, bad)) + px(4) for u in uses))
        s.setWidth(s.width() + 2 * px(self.PAD))
        return s

    @staticmethod
    def _pill_font(font) -> QFont:
        f = QFont(font)
        f.setBold(True)
        return f

    @staticmethod
    def _pill_text(u: str, bad) -> str:
        return f"{WARN} {u}" if u and u in bad else (u or NO_USE)

    def _pill_width(self, font, text: str) -> int:
        return QFontMetrics(self._pill_font(font)).horizontalAdvance(text or NO_USE) + px(18)

    def _paint_uses(self, painter, rect, font, uses, bad=()) -> None:
        """용도(게임) 딱지: 게임마다 다른 색. 아직 안 정했으면 테두리만.
        bad: 정지된 게임 → 빨간 테두리 + ⚠ (용도를 바꿔야 한다는 경고)"""
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        f = self._pill_font(font)
        painter.setFont(f)
        h = min(rect.height() - px(8), QFontMetrics(f).height() + px(6))
        x = rect.left()
        for u in uses:
            text = self._pill_text(u, bad)
            w = self._pill_width(font, text)
            r = QRectF(x + 0.5, rect.center().y() - h / 2 + 0.5, w - 1, h)
            if u:
                bg, fg = game_colors(u)
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(bg))
            else:
                fg = T("muted")
                painter.setPen(QPen(QColor(T("input_border")), 1))
                painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(r, h / 2, h / 2)
            if u and u in bad:
                painter.setPen(QPen(QColor(T("danger")), px(2)))
                painter.setBrush(Qt.NoBrush)
                painter.drawRoundedRect(r.adjusted(-1, -1, 1, 1), h / 2 + 1, h / 2 + 1)
            painter.setPen(QColor(fg))
            painter.drawText(r, Qt.AlignCenter, text)
            x += w + px(4)
        painter.restore()

    def paint(self, painter, option, index) -> None:
        r = option.rect
        opt = QStyleOptionViewItem(option)
        if opt.state & QStyle.State_Selected:  # 선택 배경은 여백까지 칸 전체에
            painter.fillRect(r, QColor(T("accent_soft")))
            opt.state &= ~QStyle.State_Selected
        opt.state &= ~QStyle.State_HasFocus
        pad = px(self.PAD)
        opt.rect = r.adjusted(pad, 0, -pad, 0)
        uses = index.data(USES_ROLE)
        if uses:
            self._paint_uses(painter, opt.rect, opt.font, uses, index.data(BAN_USES_ROLE) or ())
        else:
            super().paint(painter, opt, index)
        painter.save()
        painter.fillRect(r.right(), r.top(), 1, r.height(), QColor(T("col_line")))
        if index.data(Qt.UserRole + 1):  # 묶음(컴퓨터)의 마지막 줄 → 더 굵고 진하게
            painter.fillRect(r.left(), r.bottom() - 2, r.width(), 3, QColor(T("group_line")))
        else:
            painter.fillRect(r.left(), r.bottom() - 1, r.width(), 2, QColor(T("row_line")))
        clicks = getattr(self.parent(), "char_clicks", None)
        if clicks is not None and clicks.is_picked(index.row(), index.column()):   # 고른 캐릭터 칸
            painter.setPen(QPen(QColor(T("accent_text")), 2))
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(r.adjusted(1, 1, -2, -3))
        painter.restore()


def style_table(table: QTableWidget) -> None:
    """모든 표에 같은 모양: 단색 배경 + 직접 그리는 구분선."""
    table.setShowGrid(False)
    table.setAlternatingRowColors(False)
    table.setWordWrap(False)
    table.setTextElideMode(Qt.ElideRight)
    table.setItemDelegate(GridDelegate(table))


def fit_rows(table, base: int) -> None:
    """줄 높이: 기본 base(px, 배율 적용된 값), 여러 줄 글('\n')이 든 줄은 그 줄 수가 다 보이게."""
    from PySide6.QtGui import QFontMetrics
    table.ensurePolished()
    ls = QFontMetrics(table.font()).lineSpacing()
    for r in range(table.rowCount()):
        lines = 1
        for c in range(table.columnCount()):
            it = table.item(r, c)
            if it is not None and it.text():
                lines = max(lines, it.text().count("\n") + 1)
        want = max(base, lines * ls + px(12))
        if table.rowHeight(r) != want:
            table.setRowHeight(r, want)


def page() -> tuple[QWidget, QVBoxLayout]:
    w = QWidget()
    w.setObjectName("page")
    lay = QVBoxLayout(w)
    lay.setContentsMargins(28, 24, 28, 20)
    lay.setSpacing(16)
    return w, lay


def app_icon():
    """프로그램 아이콘 (창 제목줄/작업표시줄)."""
    import base64
    from PySide6.QtGui import QIcon, QPixmap
    from .icon_data import ICON_PNG_B64
    pm = QPixmap()
    pm.loadFromData(base64.b64decode("".join(ICON_PNG_B64)), "PNG")
    return QIcon(pm)


def apply_native_icon(widget, exe_path: str | None = None) -> bool:
    """작업표시줄/제목줄 아이콘을 exe 안에 든 아이콘으로 직접 정한다 (Windows가 원하는 크기로).
    exe로 실행할 때만 (개발용 실행은 python.exe 아이콘이라 건너뜀). 성공하면 True."""
    import sys
    if sys.platform != "win32":
        return False
    from ..selfname import current_exe
    path = exe_path or (str(current_exe()) if getattr(sys, "frozen", False) else None)
    if not path:
        return False
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        user32.PrivateExtractIconsW.argtypes = [wintypes.LPCWSTR, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                                ctypes.POINTER(wintypes.HICON), ctypes.POINTER(wintypes.UINT),
                                                wintypes.UINT, wintypes.UINT]
        user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.SendMessageW.restype = wintypes.LPARAM
        hwnd = int(widget.winId())
        ok = False
        # ICON_BIG(1) = 작업표시줄/Alt+Tab, ICON_SMALL(0) = 제목줄. 크기는 지금 화면 배율 기준 시스템 값
        for which, metric in ((1, 11), (0, 49)):   # SM_CXICON, SM_CXSMICON
            size = user32.GetSystemMetricsForDpi(metric, user32.GetDpiForWindow(hwnd)) \
                if hasattr(user32, "GetDpiForWindow") else user32.GetSystemMetrics(metric)
            hicon = wintypes.HICON()
            if user32.PrivateExtractIconsW(path, 0, size, size, ctypes.byref(hicon), None, 1, 0) == 1 and hicon:
                user32.SendMessageW(hwnd, 0x0080, which, ctypes.cast(hicon, ctypes.c_void_p).value)  # WM_SETICON
                ok = True
        return ok
    except Exception:
        return False


def refresh_shell_icons_once(version: str) -> None:
    """새 버전으로 처음 켰을 때 한 번만 Windows 아이콘 캐시를 새로 고친다
    (아이콘이 없던 예전 버전 exe의 빈 아이콘이 작업표시줄에 남아 있는 경우)."""
    import sys
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return
    try:
        from .connect import settings
        s = settings()
        if s.value("icon_refreshed_for", "") == version:
            return
        import ctypes
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)   # SHCNE_ASSOCCHANGED
        s.setValue("icon_refreshed_for", version)
    except Exception:
        pass


def copy_text(text: str) -> None:
    QApplication.clipboard().setText(text)


def zoom_rows(nav, base: int) -> int:
    """표 확대에 맞춘 줄 높이 (칸 안 버튼·상자가 들어가게 너무 작아지지는 않게)."""
    return px(base * max(nav.zoom if nav else 1.0, 0.85))


def fit_columns(table, mins: dict | None = None, caps: dict | None = None) -> None:
    """열 너비를 제목과 내용이 잘리지 않게 맞춘다.

    제목(굵은 글씨 + 좌우 여백)과 각 칸의 글자(여러 줄이면 가장 긴 줄)·칸 안 위젯의 크기 중 가장 큰 값.
    mins/caps = {열 번호: 최소/최대 px(배율 전)} — 아주 긴 글(결과, 로그 등)은 caps로 막고 툴팁으로 보이게 한다.
    """
    from PySide6.QtGui import QFont, QFontMetrics
    hdr = table.horizontalHeader()
    table.ensurePolished()   # 확대/축소로 바뀐 글자 크기를 반영
    hf = QFont(table.font())
    hf.setBold(True)
    hfm = QFontMetrics(hf)
    cfm = QFontMetrics(table.font())
    for c in range(table.columnCount()):
        if table.isColumnHidden(c):
            continue
        head = table.horizontalHeaderItem(c)
        w = max(hfm.horizontalAdvance(line) for line in (head.text() if head else "").split("\n")) + px(34)
        for r in range(table.rowCount()):
            it = table.item(r, c)
            if it is not None and it.text():
                f = it.data(Qt.FontRole)
                fm = QFontMetrics(f) if f is not None else cfm
                w = max(w, max(fm.horizontalAdvance(line) for line in it.text().split("\n")) + px(40))
            cw = table.cellWidget(r, c)
            if cw is not None:
                w = max(w, cw.sizeHint().width() + px(6))
        zoom = getattr(table, "_zoom", 1.0)
        if mins and c in mins:
            w = max(w, px(mins[c] * zoom))
        if caps and c in caps:
            w = min(w, px(caps[c] * zoom))
        table.setColumnWidth(c, w)
    hdr.setMinimumSectionSize(px(36))


class _WheelGuard(QObject):
    """마우스가 지나가다 휠을 굴려도 값이 바뀌지 않게: 칸을 눌러서 선택(포커스)했을 때만 휠이 먹힌다."""

    def eventFilter(self, obj, ev) -> bool:
        if ev.type() == QEvent.Wheel and not obj.hasFocus():
            ev.ignore()
            return True
        return False


_wheel_guard = _WheelGuard()


def wheel_only_when_focused(*widgets) -> None:
    for w in widgets:
        w.setFocusPolicy(Qt.StrongFocus)
        w.installEventFilter(_wheel_guard)


def run_safely(parent: QWidget, fn, *args) -> bool:
    """저장소 작업을 실행하고, 오류가 나면 알림창을 띄운다. 성공하면 True."""
    try:
        fn(*args)
        return True
    except RepoError as e:
        QMessageBox.warning(parent, "확인 필요", str(e))
        return False


class FlowLayout(QLayout):
    """버튼 줄: 자리가 모자라면 다음 줄로 넘어간다 (창을 좁혀도 버튼이 잘리지 않게)."""

    def __init__(self, parent=None, spacing: int = 6):
        super().__init__(parent)
        self._items: list = []
        self._sp = spacing
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, i):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientations(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, w: int) -> int:
        return self._place(QRect(0, 0, w, 0), move=False)

    def setGeometry(self, rect) -> None:
        super().setGeometry(rect)
        self._place(rect, move=True)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        s = QSize()
        for it in self._items:
            s = s.expandedTo(it.minimumSize())
        m = self.contentsMargins()
        return s + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _place(self, rect, move: bool) -> int:
        m = self.contentsMargins()
        r = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x, y, line_h = r.x(), r.y(), 0
        for it in self._items:
            if it.widget() is not None and it.widget().isHidden():
                continue
            hint = it.sizeHint()
            if x + hint.width() > r.right() + 1 and line_h > 0:
                x = r.x()
                y += line_h + self._sp
                line_h = 0
            if move:
                it.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width() + self._sp
            line_h = max(line_h, hint.height())
        return y + line_h - rect.y() + m.bottom()


def _set_block_icon(lab: QLabel) -> None:
    from .progicons import pixmap
    lab.setPixmap(pixmap(lab.property("icon_key"), px(18)))


def refresh_block_icons(root: QWidget) -> None:
    """화면 배율을 바꾼 뒤 묶음 아이콘 크기 다시 맞추기."""
    for lab in root.findChildren(QLabel, "cmdIcon"):
        _set_block_icon(lab)


class _Block(QFrame):
    """버튼이 없는 묶음(체크 상자만 있는 것 등)도 버튼 묶음과 높이가 같게."""

    def __init__(self):
        super().__init__()
        self._ref = QPushButton("가", self)   # 높이 기준 (보이지 않음)
        self._ref.hide()

    def _fit(self, s: QSize) -> QSize:
        lay = self.layout()
        if lay is None:
            return s
        m = lay.contentsMargins()
        border = max(0, s.height() - lay.sizeHint().height())
        return QSize(s.width(), max(s.height(), self._ref.sizeHint().height() + m.top() + m.bottom() + border))

    def sizeHint(self) -> QSize:
        return self._fit(super().sizeHint())

    def minimumSizeHint(self) -> QSize:
        return self._fit(super().minimumSizeHint())


def block(title: str, *widgets, tip: str = "", main: bool = False, icon: str = "", tone: str = "") -> QFrame:
    """테두리 있는 버튼 묶음: 왼쪽에 (아이콘과) 이름, 오른쪽에 버튼들. '|' 는 묶음 안의 구분선, 문자열은 흐린 글자.
    icon = progicons의 이름, tone = 그 프로그램 색으로 살짝 물들이기 (progicons.TONES)."""
    f = _Block()
    f.setObjectName("cmdBlock")
    f.setProperty("main", main)
    if tone:
        f.setProperty("tone", tone)
    h = QHBoxLayout(f)
    h.setContentsMargins(px(10 if icon else 12), px(4), px(8), px(4))
    h.setSpacing(px(6))
    if icon:
        ic = QLabel()
        ic.setObjectName("cmdIcon")
        ic.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)   # 남는 폭에 늘어나 이름이 밀리지 않게
        ic.setProperty("icon_key", icon)
        _set_block_icon(ic)
        if tip:
            ic.setToolTip(tip)
        h.addWidget(ic)
    t = QLabel(title)
    t.setObjectName("cmdTitle")
    if tip:
        t.setToolTip(tip)
    h.addWidget(t)
    h.addSpacing(px(4))
    for x in widgets:
        if x is None:
            continue
        if x == "|":
            h.addSpacing(px(2))
            h.addWidget(vline())
            h.addSpacing(px(2))
        else:
            h.addWidget(muted(x) if isinstance(x, str) else x)
    return f


class BlockRows(QWidget):
    """버튼 묶음을 바둑판처럼: 모든 칸이 같은 크기, 한 줄에 들어가는 만큼 (최대 max_cols칸).
    이름 자리 폭도 모두 같고 버튼은 칸을 똑같이 나눠 채워서 가로세로 줄이 맞는다."""

    def __init__(self, blocks, max_cols: int = 4, spacing: int = 6):
        super().__init__()
        self.blocks = [b for b in blocks if b is not None]
        self.max_cols = max_cols
        self._cols = 0
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(spacing)
        for b in self.blocks:
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            lay = b.layout()
            lay.setSpacing(px(4))
            for i in range(lay.count()):
                w = lay.itemAt(i).widget()
                if isinstance(w, QPushButton):
                    w.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
                    lay.setStretch(i, 1)
            if not b.findChildren(QPushButton):
                lay.addStretch(1)      # 버튼이 없는 칸은 왼쪽부터
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)

    def relayout(self, force: bool = False) -> None:
        if not self.blocks:
            return
        labs = [lab for b in self.blocks for lab in b.findChildren(QLabel, "cmdTitle")]
        tw = max(lab.fontMetrics().horizontalAdvance(lab.text()) for lab in labs) + px(4)
        for lab in labs:
            if lab.minimumWidth() != tw or lab.maximumWidth() != tw:
                lab.setFixedWidth(tw)
        need = max(b.minimumSizeHint().width() for b in self.blocks)
        self.setMinimumWidth(need)
        sp = self.grid.spacing()
        n = max(1, min(self.max_cols, len(self.blocks), (self.width() + sp) // (need + sp)))
        if n == self._cols and not force:
            return
        self._cols = n
        for b in self.blocks:
            self.grid.removeWidget(b)
        for c in range(self.max_cols):
            self.grid.setColumnStretch(c, 1 if c < n else 0)
            self.grid.setColumnMinimumWidth(c, need if c < n else 0)
        for i, b in enumerate(self.blocks):
            self.grid.addWidget(b, i // n, i % n)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self.relayout()

    def showEvent(self, e) -> None:
        super().showEvent(e)
        self.relayout(force=True)


class Fold(QWidget):
    """접기/펼치기 칸: 머리줄의 [▾ 이름]을 누르면 아래 내용을 접거나 편다.
    head_widgets = 머리줄 오른쪽에 늘 보이는 것들 (접어도 보임). on_toggle(열림) 으로 알려 줌."""

    def __init__(self, title: str, body: QWidget, opened: bool = True, head_widgets=(), on_toggle=None, tip: str = ""):
        super().__init__()
        self.title = title
        self.body = body
        self.on_toggle = on_toggle
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(px(6))
        self.head = QWidget()
        h = QHBoxLayout(self.head)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(px(8))
        self.btn = QPushButton()
        self.btn.setObjectName("foldBtn")
        self.btn.setCursor(Qt.PointingHandCursor)
        self.btn.setToolTip(tip or "눌러서 접기 / 펼치기")
        self.btn.clicked.connect(lambda: self.set_open(not self.opened))
        h.addWidget(self.btn)
        for w in head_widgets:
            h.addWidget(w)
        line = QFrame()
        line.setObjectName("foldLine")
        line.setFixedHeight(1)
        h.addWidget(line, 1, Qt.AlignVCenter)
        v.addWidget(self.head)
        v.addWidget(body, 1)
        self.opened = not opened
        self.set_open(opened, notify=False)

    def set_open(self, on: bool, notify: bool = True) -> None:
        if on == self.opened:
            return
        self.opened = on
        self.btn.setText(("▼  " if on else "▶  ") + self.title + ("" if on else "  (접힘 · 눌러서 펼치기)"))
        self.body.setVisible(on)
        if notify and self.on_toggle:
            self.on_toggle(on)


def group(*widgets, spacing: int = 6) -> QWidget:
    """여러 위젯을 한 덩어리로 (줄바꿈될 때 같이 다님). 문자열은 흐린 글자로."""
    w = QWidget()
    h = QHBoxLayout(w)
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(spacing)
    for x in widgets:
        if x is None:
            continue
        h.addWidget(muted(x) if isinstance(x, str) else x)
    return w
