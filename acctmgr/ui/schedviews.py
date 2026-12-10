"""시간표 탭의 '주간 일정'과 '패턴 점검' (기존 관제탑에서 옮김).

- 주간 일정: 고른 날부터 7일 또는 30일(v7.7). [그래프 + 표 / 그래프 / 표 / 가동·휴식] (30일은 일자별 표 생략)
  그래프 = 번호마다 7일 가로 막대 (A군 위, B군 아래, 지금 접속중은 초록, 끝난 것은 흐리게) + 아래 동시 가동 대수
- 패턴 점검: 앞으로 14일 시간표(파티 반영)에서 같은 시각 반복 · 같이 켜고 끄기 · 똑같은 가동 시간을 찾고,
  관리자는 그 계정을 [다시 섞기] (내일부터, 실행 전 시간표는 백업 → [되돌리기])
계산은 acctmgr/schedcheck.py.
"""
from __future__ import annotations

import html
from datetime import timedelta

from PySide6.QtCore import QDate, QEvent, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (
    QAbstractItemView, QButtonGroup, QComboBox, QDateEdit, QFrame, QHBoxLayout, QHeaderView, QLabel, QMessageBox,
    QScrollArea, QSizePolicy, QTableWidget, QTableWidgetItem, QToolTip, QVBoxLayout, QWidget,
)

from .. import logsetup
from .. import schedcheck as C
from .. import schedule as E
from ..db import RepoError
from . import sheet as _sheet
from .bg import bg, reload_async
from .common import FlowLayout, T, button, group, muted, px, style_table, wheel_only_when_focused
from .pcboard import slot_view

DAY = E.DAY_MS
H = E.PT_H
M = E.PT_M
WD = ["월", "화", "수", "목", "금", "토", "일"]
WK_MODES = [("both", "그래프 + 표"), ("graph", "그래프"), ("table", "표"), ("rest", "가동·휴식")]
A_COL, B_COL = "#3B8EF0", "#F08A2B"


def _kst_qdate(days: int = 0) -> QDate:
    d = E.kst_now() + timedelta(days=days)
    return QDate(d.year, d.month, d.day)


def _chips(names: list[str], checked: int, on_click) -> tuple[QWidget, QButtonGroup]:
    w = QWidget()
    row = QHBoxLayout(w)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(6)
    grp = QButtonGroup(w)
    for i, n in enumerate(names):
        b = button(n, "chip")
        b.setCheckable(True)
        grp.addButton(b, i)
        row.addWidget(b)
    grp.button(max(0, checked)).setChecked(True)
    grp.idClicked.connect(on_click)
    return w, grp


def _item(text: str, tip: str = "", center: bool = False, color: str = "", bold: bool = False) -> QTableWidgetItem:
    it = QTableWidgetItem(text)
    it.setFlags(Qt.ItemIsEnabled)
    if tip:
        it.setToolTip(tip)
    if center:
        it.setTextAlignment(Qt.AlignCenter)
    if color:
        it.setForeground(QColor(color))
    if bold:
        f = QFont()
        f.setBold(True)
        it.setFont(f)
    return it


def _table(cols: list[str]) -> QTableWidget:
    t = QTableWidget(0, len(cols))
    t.setHorizontalHeaderLabels(cols)
    t.verticalHeader().setVisible(False)
    style_table(t)
    t.setSelectionMode(QAbstractItemView.NoSelection)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
    t.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)   # 표는 줄을 모두 보여 주고, 화면 전체가 스크롤됨
    return t


def _fit_height(t: QTableWidget) -> None:
    t.resizeRowsToContents()
    h = t.horizontalHeader().height() + sum(t.rowHeight(r) for r in range(t.rowCount())) + 2 * t.frameWidth()
    bar = t.horizontalScrollBar().sizeHint().height()
    t.setFixedHeight(h + bar + px(2))


def _hours(ms: float) -> str:
    return f"{ms / H:.1f}h"


def _char_of(tab, a: int, g: str) -> tuple[str, str, str]:
    """(게임, 대표 캐릭터 닉네임, 레벨·직업) — 그 번호 컴퓨터의 A=1자리, B=2자리"""
    board = getattr(tab, "board", None)
    pc = next((p for p in getattr(board, "pcs", []) if p.no == a), None)
    if pc is None:
        return "", "", ""
    _aid, acc, game, ch = slot_view(pc, 1 if g == "A" else 2, getattr(board, "accs", {}))
    if acc is None:
        return "", "", ""
    return game or "", (ch.nickname if ch else acc.login_id), (ch.lj if ch else "")


# ================================================================ 주간 그래프
class WeekGraph(QWidget):
    LABEL_W = 70
    HEAD_H = 36
    LOAD_H = 64

    def __init__(self):
        super().__init__()
        self.rows: list[tuple[str, list]] = []   # (글, [(군, 접속, 종료, 툴팁)])
        self.w_start = 0
        self.now = 0
        self.single = False
        self.load_a: list[int] = []
        self.load_b: list[int] = []
        self.nd = 7
        self._bars: list[tuple[QRectF, str]] = []
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMinimumWidth(px(700))

    def row_h(self) -> int:
        return px(22) if self.single else px(36)

    def set_data(self, rows, w_start, now, single, load_a, load_b, nd: int = 7) -> None:
        self.rows, self.w_start, self.now, self.single, self.nd = rows, w_start, now, single, nd
        self.load_a, self.load_b = load_a, load_b
        self.setFixedHeight(px(self.HEAD_H) + len(rows) * (self.row_h() + px(3)) + px(self.LOAD_H) + px(14))
        self.update()

    def _x(self, ms: float, left: float, width: float) -> float:
        return left + (ms - self.w_start) / (self.nd * DAY) * width

    def event(self, e) -> bool:
        if e.type() == QEvent.ToolTip:
            pos = e.position() if hasattr(e, "position") else e.pos()
            tip = next((t for r, t in self._bars if r.contains(QPointF(pos))), "")
            if tip:
                QToolTip.showText(e.globalPos(), tip, self)
            else:
                QToolTip.hideText()
                e.ignore()
            return True
        return super().event(e)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        left = float(px(self.LABEL_W))
        width = self.width() - left - px(4)
        top = float(px(self.HEAD_H))
        rh, gap = self.row_h(), px(3)
        f = QFont(self.font())
        f.setPixelSize(px(11))
        p.setFont(f)
        line, faint, ink, muted_c = QColor(T("line")), QColor(T("faint")), QColor(T("ink")), QColor(T("muted"))
        # 날짜 머리 (30일: 날짜 아래 요일)
        nd = self.nd
        for i in range(nd):
            d = E.local_dt(self.w_start + i * DAY)
            x0 = self._x(self.w_start + i * DAY, left, width)
            wd = d.weekday()
            col = QColor(T("accent_text")) if wd == 5 else QColor(T("danger")) if wd == 6 else ink
            p.setPen(col)
            fb = QFont(f)
            fb.setBold(True)
            if nd > 7:
                fb.setPixelSize(px(10))
            p.setFont(fb)
            p.drawText(QRectF(x0, 0, width / nd, px(18)), Qt.AlignCenter,
                       f"{d.month:02d}/{d.day:02d} ({WD[wd]})" if nd <= 7 else
                       (f"{d.month}/{d.day}" if (i == 0 or d.day == 1) else str(d.day)))
            p.setFont(f)
            p.setPen(faint if nd <= 7 else col)
            p.drawText(QRectF(x0, px(17), width / nd, px(16)), Qt.AlignCenter, "00 · 12시 · 24" if nd <= 7 else WD[wd])
        body_h = len(self.rows) * (rh + gap)
        bottom = top + body_h + px(self.LOAD_H) + px(6)
        # 세로 줄: 날 경계 + 정오 (30일: 7일마다 진한 줄)
        for i in range(nd + 1):
            x = self._x(self.w_start + i * DAY, left, width)
            strong = nd <= 7 or i % 7 == 0
            p.setPen(QPen(QColor(T("muted")) if (nd > 7 and strong) else line, 1.6 if (nd > 7 and strong) else 1))
            p.drawLine(QPointF(x, top - px(2)), QPointF(x, bottom))
            if i < nd and nd <= 7:
                xn = self._x(self.w_start + i * DAY + DAY / 2, left, width)
                p.setPen(QPen(line, 1, Qt.DotLine))
                p.drawLine(QPointF(xn, top), QPointF(xn, bottom))
        # 번호 줄
        self._bars = []
        track = QColor(T("surface2"))
        for ri, (label, bars) in enumerate(self.rows):
            y = top + ri * (rh + gap)
            p.setPen(muted_c)
            p.drawText(QRectF(0, y, left - px(6), rh), Qt.AlignRight | Qt.AlignVCenter, label)
            path = QPainterPath()
            path.addRoundedRect(QRectF(left, y, width, rh), px(4), px(4))
            p.fillPath(path, track)
            for g, s, e, tip in bars:
                cs, ce = max(s, self.w_start), min(e, self.w_start + nd * DAY)
                x0, x1 = self._x(cs, left, width), self._x(ce, left, width)
                if self.single:
                    by, bh = y + px(3), rh - px(6)
                else:
                    half = (rh - px(6)) / 2
                    by, bh = (y + px(2), half) if g == "A" else (y + px(4) + half, half)
                r = QRectF(x0, by, max(px(2), x1 - x0), bh)
                on = s <= self.now < e
                col = QColor(T("success")) if on else QColor(A_COL if g == "A" else B_COL)
                p.save()
                if self.now >= e:
                    p.setOpacity(0.5)
                bp = QPainterPath()
                bp.addRoundedRect(r, px(3), px(3))
                p.fillPath(bp, col)
                label_t = f"{g} {(e - s) / H:.1f}h" if r.width() >= px(48) else (g if r.width() >= px(16) else "")
                if label_t:
                    fb = QFont(f)
                    fb.setPixelSize(px(10))
                    fb.setBold(True)
                    p.setFont(fb)
                    p.setPen(QColor("#0B1A12") if on else QColor("#FFFFFF") if g == "A" else QColor("#1A1206"))
                    p.drawText(r, Qt.AlignCenter, label_t)
                    p.setFont(f)
                p.restore()
                self._bars.append((r, tip))
        # 동시 가동 (1시간 단위)
        ly = top + body_h + px(6)
        lh = float(px(self.LOAD_H)) - px(4)
        n = len(self.load_a)
        if n:
            tot = [a + b for a, b in zip(self.load_a, self.load_b)]
            mx = max(8, max(tot))
            avg = sum(tot) / n
            p.setPen(muted_c)
            p.drawText(QRectF(0, ly, left - px(6), lh), Qt.AlignRight | Qt.AlignVCenter, f"동시 가동\n평균 {avg:.1f}대")
            path = QPainterPath()
            path.addRoundedRect(QRectF(left, ly, width, lh), px(4), px(4))
            p.fillPath(path, track)

            def pts(vals):
                return [QPointF(left + (k + 0.5) / n * width, ly + lh - v / mx * (lh - px(4))) for k, v in enumerate(vals)]

            def poly(vals):
                return QPolygonF([QPointF(left, ly + lh)] + pts(vals) + [QPointF(left + width, ly + lh)])
            p.setPen(Qt.NoPen)
            c = QColor(B_COL)
            c.setAlpha(90)
            p.setBrush(c)
            p.drawPolygon(poly(tot))
            c = QColor(A_COL)
            c.setAlpha(110)
            p.setBrush(c)
            p.drawPolygon(poly(self.load_a))
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(T("success")), 1.6))
            p.drawPolyline(QPolygonF(pts(tot)))
            p.setPen(faint)
            p.drawText(QRectF(left + px(4), ly, width, px(14)), Qt.AlignLeft | Qt.AlignTop, f"최대 {max(tot)}대")
        # 지금
        if self.w_start <= self.now <= self.w_start + nd * DAY:
            x = self._x(self.now, left, width)
            p.setPen(QPen(QColor(T("danger")), 1.5))
            p.drawLine(QPointF(x, top - px(4)), QPointF(x, bottom))
        p.end()


# ================================================================ 주간 일정
class WeekView(QScrollArea):
    def __init__(self, tab):
        super().__init__()
        self.tab = tab
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        host = QWidget()
        host.setObjectName("scrollHost")
        self.setWidget(host)
        lay = QVBoxLayout(host)
        lay.setContentsMargins(0, 0, px(6), 0)
        lay.setSpacing(10)
        top = QWidget()
        row = FlowLayout(top, spacing=8)
        self.date = QDateEdit(_kst_qdate())
        self.date.setCalendarPopup(True)
        self.date.setDisplayFormat("yyyy-MM-dd (ddd)")
        wheel_only_when_focused(self.date)
        self.date.dateChanged.connect(self.refresh)
        row.addWidget(group(button("◀", "zoom", lambda: self._move(-self.nd()), "앞으로"), self.date,
                            button("▶", "zoom", lambda: self._move(self.nd()), "뒤로"),
                            button("오늘부터", "", lambda: self.date.setDate(_kst_qdate()), "오늘(한국 시간)부터")))
        span_chips, self.span_group = _chips(["7일", "30일"], 1 if str(_sheet.settings().value("wk_span", "7")) == "30" else 0,
                                             self._span)
        row.addWidget(span_chips)
        self.grp = QComboBox()
        self.grp.addItems(["A·B군", "A군", "B군"])
        self.grp.currentIndexChanged.connect(self.refresh)
        wheel_only_when_focused(self.grp)
        row.addWidget(group("군", self.grp))
        keys = [k for k, _ in WK_MODES]
        want = _sheet.settings().value("wk_mode", "both")
        chips, self.mode_group = _chips([t for _, t in WK_MODES], keys.index(want) if want in keys else 0, self._mode)
        row.addWidget(chips)
        lay.addWidget(top)
        self.title = QLabel()
        self.title.setTextFormat(Qt.RichText)
        self.title.setWordWrap(True)
        lay.addWidget(self.title)
        self.graph = WeekGraph()
        lay.addWidget(self.graph)
        self.table_title = QLabel("<b>주간 일자별 상세 시간표</b>")
        lay.addWidget(self.table_title)
        self.table_30 = muted("📋 일자별 상세 시간표는 7일 보기에서 보여요. (30일 보기는 그래프만)")
        lay.addWidget(self.table_30)
        self.table = _table(["번호", "군", "게임", "캐릭터"] + [""] * 7)
        lay.addWidget(self.table)
        self.rest_title = QLabel()
        self.rest_title.setTextFormat(Qt.RichText)
        self.rest_title.setWordWrap(True)
        lay.addWidget(self.rest_title)
        self.rest = _table(["번호", "군", "캐릭터", "세션 순서 (접속→종료 가동 · 쉼 = 다음 접속까지 휴식)",
                            "평균 가동", "평균 휴식", "가장 짧은 휴식", "기간 합계"])
        self.rest.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        lay.addWidget(self.rest)
        lay.addStretch(1)
        self._sig = None
        self.timer = QTimer(self)
        self.timer.timeout.connect(lambda: self.isVisible() and self.refresh())
        self.timer.start(60000)
        self._apply_mode()

    def _move(self, n: int) -> None:
        self.date.setDate(self.date.date().addDays(n))

    def mode(self) -> str:
        return WK_MODES[max(0, self.mode_group.checkedId())][0]

    def nd(self) -> int:
        return 30 if self.span_group.checkedId() == 1 else 7

    def _span(self, _i: int) -> None:
        _sheet.settings().setValue("wk_span", str(self.nd()))
        self._apply_mode()
        self._sig = None
        self.refresh()

    def _mode(self, _i: int) -> None:
        _sheet.settings().setValue("wk_mode", self.mode())
        self._apply_mode()
        self._sig = None
        self.refresh()

    def _apply_mode(self) -> None:
        m = self.mode()
        for w in (self.title, self.graph):
            w.setVisible(m in ("both", "graph"))
        for w in (self.table_title, self.table):
            w.setVisible(m in ("both", "table") and self.nd() == 7)
        self.table_30.setVisible(m in ("both", "table") and self.nd() != 7)
        for w in (self.rest_title, self.rest):
            w.setVisible(m == "rest")

    def refresh(self) -> None:
        S = self.tab.S
        if S is None:
            return
        now = E.kst_now_ms()
        picked = self.date.date().toString("yyyy-MM-dd")
        w_start = E.day_ms(picked)
        nd = self.nd()
        w_end = w_start + nd * DAY
        groups = [("A", "B"), ("A",), ("B",)][max(0, self.grp.currentIndex())]
        sig = (id(S), picked, groups, self.mode(), nd, now // (5 * M), T("ink"), px(10))
        if sig == self._sig:
            return
        self._sig = sig
        accts = S.all_nums()
        m = self.mode()
        if m in ("both", "graph"):
            self._fill_graph(S, accts, groups, w_start, w_end, now)
        if m in ("both", "table") and nd == 7:
            self._fill_table(S, accts, groups, w_start)
        if m == "rest":
            self._fill_rest(S, accts, groups, w_start, w_end)

    # ----- 그래프
    def _fill_graph(self, S, accts, groups, w_start, w_end, now) -> None:
        nd = (w_end - w_start) // DAY
        slots = nd * 24
        load = {"A": [0] * slots, "B": [0] * slots}
        rows = []
        for a in accts:
            bars = []
            for g in groups:
                if not S.is_used(a, g):
                    continue
                for r in S.sched_list(a, g):
                    try:
                        s, e = E.session_for(r, r["d"])
                    except (KeyError, TypeError, ValueError):
                        continue
                    if e <= w_start or s >= w_end:
                        continue
                    for k in range(max(0, (s - w_start) // H), min(slots, -(-(e - w_start) // H))):
                        load[g][k] += 1
                    game, nick, _lj = _char_of(self.tab, a, g)
                    party = (r.get("_pt") or {}).get("name") or ""
                    tip = (f"{a:02d}번 {g}군" + (f" · {game}" if game else "") + (f" · {nick}" if nick else "")
                           + f"\n{E.fmt_date(s)} {E.local_dt(s).strftime('%H:%M')} ~ "
                           + ("익일 " if E.fmt_date(e) != E.fmt_date(s) else "") + E.local_dt(e).strftime("%H:%M")
                           + f" ({(e - s) / H:.1f}시간)" + (f"\n파티: {party}" if party else ""))
                    bars.append((g, s, e, tip))
            if any(S.is_used(a, g) for g in groups):
                rows.append((f"{a:02d}번", bars))
        self.graph.set_data(rows, w_start, now, len(groups) == 1, load["A"], load["B"], nd)
        d0, d6 = E.fmt_date(w_start), E.fmt_date(w_start + (nd - 1) * DAY)
        self.title.setText(f"<b>{'월간 30일' if nd == 30 else '주간 7일'} 가동 그래프</b> ({d0} ~ {d6}) &nbsp; "
                           f"<span style='color:{A_COL}'>■</span> A군 (위) &nbsp; <span style='color:{B_COL}'>■</span> B군 (아래) &nbsp; "
                           f"<span style='color:{T('success')}'>■</span> 지금 접속중 &nbsp; "
                           f"<span style='color:{T('danger')}'>|</span> 지금 &nbsp; "
                           f"<span style='color:{T('muted')}'>· 막대에 마우스를 올리면 시각 · 흐린 막대 = 끝난 세션</span>")

    # ----- 표
    def _fill_table(self, S, accts, groups, w_start) -> None:
        t = self.table
        days = [w_start + i * DAY for i in range(7)]
        for i, d in enumerate(days):
            dt = E.local_dt(d)
            it = QTableWidgetItem(f"{dt.month:02d}/{dt.day:02d}({WD[dt.weekday()]})")
            if dt.weekday() >= 5:
                it.setForeground(QColor(T("accent_text") if dt.weekday() == 5 else T("danger")))
            t.setHorizontalHeaderItem(4 + i, it)
        lines = []
        for a in accts:
            for g in groups:
                if not S.is_used(a, g):
                    continue
                lst = S.sched_list(a, g)
                game, nick, lj = _char_of(self.tab, a, g)
                if len(groups) == 2 and g == "B" and not lst and not nick:
                    continue
                lines.append((a, g, lst, game, nick, lj))
        t.setRowCount(len(lines))
        faint = T("faint")
        for r, (a, g, lst, game, nick, lj) in enumerate(lines):
            t.setItem(r, 0, _item(f"{a:02d}번", center=True, bold=True))
            t.setItem(r, 1, _item(g, center=True, color=A_COL if g == "A" else B_COL, bold=True))
            t.setItem(r, 2, _item(game or "—", center=True))
            t.setItem(r, 3, _item((nick or "—") + (f"\n{lj}" if lj else "")))
            for i, d in enumerate(days):
                ds = E.fmt_date(d)
                recs = [x for x in lst if x.get("d") == ds]
                if not lst:
                    t.setItem(r, 4 + i, _item("미배정" if i == 0 else "", color=faint))
                    continue
                if not recs:
                    t.setItem(r, 4 + i, _item("—", center=True, color=faint))
                    continue
                parts = []
                for x in recs:
                    cross = x.get("next") == 1 or E.hm(x["out"]) <= E.hm(x["in"])
                    parts.append(f"{x['in']} ~ {'익일 ' if cross else ''}{x['out']}" + (" (파티)" if x.get("_pt") else ""))
                t.setItem(r, 4 + i, _item("\n".join(parts), center=True))
        t.resizeColumnsToContents()
        _fit_height(t)

    # ----- 가동·휴식
    def _fill_rest(self, S, accts, groups, w_start, w_end) -> None:
        op = E.abs_settings((self.tab.data or {}).get("settings") or {})
        rest_on = bool(op.get("restOn"))
        r_lo, r_hi = float(op.get("restMin", 6)), float(op.get("restMax", 24))
        o_lo, o_hi = float(op["opMin"]), float(op["opMax"])
        rows = C.rest_rows(S, accts, groups, w_start, w_end)
        t = self.rest
        t.setRowCount(len(rows))
        all_run, all_rest = [], []
        warn, danger, acc_c, muted_c = T("warn"), T("danger"), T("accent_text"), T("muted")
        for i, row in enumerate(rows):
            a, g = row["acct"], row["grp"]
            _game, nick, _lj = _char_of(self.tab, a, g)
            chips = []
            for x in row["seq"]:
                if x[0] == "rest":
                    h = x[1] / H
                    if rest_on:
                        col = danger if h < r_lo - 0.01 else acc_c if h > r_hi + 0.01 else muted_c
                    else:
                        col = danger if h < 1 else acc_c if h >= 24 else muted_c
                    chips.append(f"<span style='color:{col}'>쉼 {h:.1f}h</span>")
                else:
                    s, e = x[1], x[2]
                    h = (e - s) / H
                    sd = E.local_dt(s)
                    bad = h > o_hi + 0.01 or h < o_lo - 0.01
                    chips.append(f"<span style='color:{warn if bad else T('ink')}'>{sd.month}/{sd.day}({WD[sd.weekday()]}) "
                                 f"{sd.strftime('%H:%M')}→{E.local_dt(e).strftime('%H:%M')} <b>{h:.1f}h</b></span>")
            lab = QLabel(" &nbsp;·&nbsp; ".join(chips))
            lab.setTextFormat(Qt.RichText)
            lab.setWordWrap(True)
            lab.setContentsMargins(px(6), px(4), px(6), px(4))
            run, rest = row["run"], row["rest"]
            all_run += run
            all_rest += rest
            avg = lambda v: _hours(sum(v) / len(v)) if v else "—"
            mn = min(rest) if rest else None
            t.setItem(i, 0, _item(f"{a:02d}", center=True, bold=True))
            t.setItem(i, 1, _item(f"{g}군", center=True, color=A_COL if g == "A" else B_COL, bold=True))
            t.setItem(i, 2, _item(nick or "—"))
            t.setItem(i, 3, _item(""))
            t.setCellWidget(i, 3, lab)
            t.setItem(i, 4, _item(avg(run), center=True))
            t.setItem(i, 5, _item(avg(rest), center=True))
            low = mn is not None and mn < (r_lo if rest_on else 1) * H - M
            t.setItem(i, 6, _item(_hours(mn) if mn is not None else "—", center=True, color=danger if low else "", bold=low))
            t.setItem(i, 7, _item(f"{len(run)}회 · {_hours(sum(run))}", center=True))
        for c in (0, 1, 2, 4, 5, 6, 7):
            t.resizeColumnToContents(c)
        QTimer.singleShot(0, self._fit_rest_rows)
        avg = lambda v: f"{sum(v) / len(v) / H:.1f}시간" if v else "—"
        rule = (f"빨강 = 휴식 기준({r_lo:g}~{r_hi:g}시간)보다 짧음 · 파랑 = 기준보다 김" if rest_on
                else "빨강 = 휴식 1시간 미만 · 파랑 = 하루 이상 쉼")
        self.rest_title.setText(
            f"<b>가동·휴식</b> <span style='color:{muted_c}'>({E.fmt_date(w_start)[5:]} ~ {E.fmt_date(w_end - 1)[5:]}, 파티 반영) · "
            f"한 번 켜서 끌 때까지 = 가동, 끄고 다음에 켤 때까지 = 쉼</span><br>"
            f"평균 가동 <b>{avg(all_run)}</b> &nbsp; 평균 휴식 <b>{avg(all_rest)}</b> &nbsp; "
            f"<span style='color:{muted_c}'>주황 = 가동 시간 기준({o_lo:g}~{o_hi:g}시간) 밖 · {rule}</span>")

    def _fit_rest_rows(self) -> None:
        t = self.rest
        w = t.columnWidth(3)
        for r in range(t.rowCount()):
            lab = t.cellWidget(r, 3)
            if lab is not None:
                t.setRowHeight(r, max(px(32), lab.heightForWidth(w) + px(2)))
        h = t.horizontalHeader().height() + sum(t.rowHeight(r) for r in range(t.rowCount())) + 2 * t.frameWidth()
        t.setFixedHeight(h + t.horizontalScrollBar().sizeHint().height() + px(2))

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        if self.rest.isVisible():
            QTimer.singleShot(0, self._fit_rest_rows)


# ================================================================ 패턴 점검
class ShapeChart(QWidget):
    """전체 모양 검사 그래프: ('bars', 값, 글, 설명, 강조) 막대 / ('dots', [(값, 설명)], 아래, 위) 점"""

    def __init__(self, chart: tuple):
        super().__init__()
        self.chart = chart
        self._tips: list[tuple[QRectF, str]] = []
        self.setMinimumWidth(px(300))
        self.setFixedHeight(px(96) if chart[0] == "bars" else px(40))

    def event(self, e) -> bool:
        if e.type() == QEvent.ToolTip:
            pos = QPointF(e.pos())
            tips = [t for r, t in self._tips if r.contains(pos)]
            if tips:
                QToolTip.showText(e.globalPos(), "\n".join(tips[:8]), self)
            else:
                QToolTip.hideText()
            return True
        return super().event(e)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        f = QFont(self.font())
        f.setPixelSize(px(10))
        p.setFont(f)
        W, Hh = float(self.width()), float(self.height())
        self._tips = []
        purple, base_c, muted_c = QColor("#9B6BFF"), QColor(T("accent")), QColor(T("muted"))
        if self.chart[0] == "bars":
            _k, vals, labs, tips, hot = self.chart
            n = len(vals)
            mx = max([1] + list(vals))
            lab_h = px(14)
            bh = Hh - lab_h - px(2)
            cw = W / max(1, n)
            for i, v in enumerate(vals):
                h = max(px(3) if v else 0, v / mx * bh)
                r = QRectF(i * cw + cw * 0.12, bh - h, cw * 0.76, h)
                bp = QPainterPath()
                bp.addRoundedRect(r, px(2), px(2))
                p.fillPath(bp, purple if (hot and hot[i]) else base_c)
                p.setPen(muted_c)
                p.drawText(QRectF(i * cw - cw, bh + px(1), cw * 3, lab_h), Qt.AlignHCenter | Qt.AlignTop, labs[i])
                self._tips.append((QRectF(i * cw, 0, cw, Hh), tips[i]))
        else:
            _k, pts, lo, hi = self.chart
            vals = [v for v, _t in pts]
            a, b = min([lo] + vals), max([hi] + vals)
            lw = px(70)
            x0, x1 = lw, W - lw
            cy = Hh / 2
            p.setPen(QPen(QColor(T("line")), 2))
            p.drawLine(QPointF(x0, cy), QPointF(x1, cy))
            p.setPen(muted_c)
            p.drawText(QRectF(0, 0, lw - px(4), Hh), Qt.AlignRight | Qt.AlignVCenter, f"{a / 60:.1f}시간")
            p.drawText(QRectF(x1 + px(4), 0, lw, Hh), Qt.AlignLeft | Qt.AlignVCenter, f"{b / 60:.1f}시간")
            c = QColor(base_c)
            c.setAlpha(190)
            p.setPen(Qt.NoPen)
            p.setBrush(c)
            for v, t in pts:
                x = x0 + (v - a) / max(1, b - a) * (x1 - x0)
                p.drawEllipse(QPointF(x, cy), px(5), px(5))
                self._tips.append((QRectF(x - px(6), 0, px(12), Hh), t))
        p.end()


class PatStrip(QWidget):
    """24시간 띠: 초록 점 = 접속, 빨간 점 = 종료, 큰 점(테두리) = 걸린 것"""

    def __init__(self, sess: list, hits: set):
        super().__init__()
        self.sess, self.hits = sess, hits
        self.setFixedHeight(px(18))
        self.setMinimumWidth(px(300))
        self._dots: list[tuple[float, str]] = []

    def event(self, e) -> bool:
        if e.type() == QEvent.ToolTip:
            x = e.pos().x()
            near = [t for dx, t in self._dots if abs(dx - x) <= px(5)]
            if near:
                QToolTip.showText(e.globalPos(), "\n".join(near[:8]), self)
            else:
                QToolTip.hideText()
            return True
        return super().event(e)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        path = QPainterPath()
        path.addRoundedRect(r, px(4), px(4))
        p.fillPath(path, QColor(T("surface2")))
        p.setPen(QPen(QColor(T("line")), 1))
        p.drawPath(path)
        for h in (6, 12, 18):
            x = r.left() + r.width() * h / 24
            p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
        self._dots = []
        cy = r.center().y()
        for s, e in self.sess:
            for t, col, what in ((s, T("success"), "접속"), (e, T("danger"), "종료")):
                d = E.local_dt(t)
                x = r.left() + r.width() * (d.hour * 60 + d.minute) / 1440
                hit = t in self.hits
                rad = px(6) if hit else px(4)
                p.setPen(QPen(QColor(T("ink")), 1.6) if hit else Qt.NoPen)
                c = QColor(col)
                c.setAlpha(240 if hit else 200)
                p.setBrush(c)
                p.drawEllipse(QPointF(x, cy), rad, rad)
                self._dots.append((x, f"{what} {d.month}/{d.day} {d.strftime('%H:%M')}"))
        p.end()


class PatternView(QScrollArea):
    def __init__(self, tab):
        super().__init__()
        self.tab = tab
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.msg = ""
        self._sig = None
        self._busy = False
        self.R = None

    def refresh(self, force: bool = False) -> None:
        S = self.tab.S
        if S is None:
            return
        now = E.kst_now_ms()
        sig = (id(S), E.fmt_date(now), self.tab.admin, T("ink"), px(10), self.msg,
               tuple(b.get("id") for b in (self.tab.data or {}).get("backups") or []))
        if sig == self._sig and not force:
            return
        if not self.isVisible() and not force:
            self._sig = None      # 보일 때 다시 (보이지 않으면 계산하지 않음)
            return
        self._sig = sig
        try:
            self.R = R = C.analyze(S, now)
        except Exception as e:   # 시간표 모양이 이상해도 화면이 죽지 않게
            logsetup.log.exception("패턴 점검 실패", exc_info=e)
            return
        pos = self.verticalScrollBar().value()
        host = QWidget()
        host.setObjectName("scrollHost")
        lay = QVBoxLayout(host)
        lay.setContentsMargins(0, 0, px(6), 0)
        lay.setSpacing(px(8))
        head = QHBoxLayout()
        title = QLabel(f"<b>패턴 점검</b> &nbsp;<span style='color:{T('muted')}'>전체 모양은 앞으로 30일, 계정별 점검은 앞으로 14일 "
                       f"시간표(파티 반영) 기준 · 사용 중인 {len(R['keys'])}개 계정</span>")
        title.setTextFormat(Qt.RichText)
        head.addWidget(title, 1)
        head.addWidget(button("다시 검사", "", self._recheck, "지금 시간표로 다시 검사해요"))
        lay.addLayout(head)
        lay.addWidget(self._shape(S))
        if self.msg:
            m = QLabel(self.msg)
            m.setWordWrap(True)
            m.setStyleSheet(f"color:{T('success')}; font-weight:bold;")
            lay.addWidget(m)
        hi = sum(1 for f in R["F"] if f["lvl"] == "high")
        mid = len(R["F"]) - hi
        ok = len(R["keys"]) - len(R["flagged"])
        summ = QLabel(f"<span style='color:{T('danger')}; font-size:{px(20)}px'><b>{hi}</b></span> 위험 &nbsp;&nbsp; "
                      f"<span style='color:{T('warn')}; font-size:{px(20)}px'><b>{mid}</b></span> 주의 &nbsp;&nbsp; "
                      f"<span style='color:{T('success')}; font-size:{px(20)}px'><b>{ok}</b></span> 계정은 걸리는 것 없음")
        summ.setTextFormat(Qt.RichText)
        lay.addWidget(summ)
        if not R["F"]:
            okl = QLabel("눈에 띄는 패턴이 없어요. 같은 시각 반복, 같이 켜고 끄기, 똑같은 가동 시간 모두 통과했어요.")
            okl.setObjectName("hintBox")
            okl.setWordWrap(True)
            lay.addWidget(okl)
        for f in R["F"]:
            lay.addWidget(self._card(f, R))
        lay.addWidget(self._history())
        helpl = QLabel(
            "<b>무엇을 보나요?</b><br>"
            "· <b>같은 시각 반복</b>: 한 계정이 14일 중 60% 이상을 같은 40분 안에 접속(또는 종료)하면 주의, 85% 이상이면 위험.<br>"
            "· <b>같이 켜고 끄기</b>: 다른 번호 두 계정이 접속·종료가 둘 다 5분 안으로 붙은 날이 있거나, 둘 다 10분 안으로 붙은 날이 2번 이상, "
            "또는 접속(또는 종료)만 10분 안으로 붙은 게 3번 이상이면 표시해요. 파티로 묶은 계정끼리는 일부러 맞춘 것이라 빼요.<br>"
            "· <b>똑같은 가동 시간</b>: 켜져 있는 시간이 매번 30분 안쪽으로 같으면 주의.<br>"
            "· <b>다시 섞기</b> (관리자): 그 계정의 <b>내일부터</b> 세션을 랜덤으로 25분~1시간 50분씩 앞뒤로 옮기고(가동 시간도 섞음), "
            "가동 시간 기준·세션 사이 1시간·같은 번호 다른 군과 안 겹치기·다른 계정과 11분 이상은 지켜요. "
            "원본 시간표가 바뀌니 마음에 안 들면 [되돌리기].")
        helpl.setObjectName("hintBox")
        helpl.setWordWrap(True)
        helpl.setTextFormat(Qt.RichText)
        lay.addWidget(helpl)
        lay.addStretch(1)
        self.setWidget(host)
        QTimer.singleShot(0, lambda: self.verticalScrollBar().setValue(pos))

    def showEvent(self, e) -> None:
        super().showEvent(e)
        QTimer.singleShot(0, self.refresh)

    def _shape(self, S) -> QWidget:
        """전체 모양 검사 (기존 관제탑 v7.7, 7항목 · 오늘 0시부터 30일)"""
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, px(6))
        v.setSpacing(px(6))
        try:
            F = C.shape_analyze(S, E.day_ms(E.kst_today()))
        except Exception as e:
            logsetup.log.exception("전체 모양 검사 실패", exc_info=e)
            F = []
        mid = sum(1 for f in F if f["lvl"] != "ok")
        tag = (f"<span style='color:{T('warn')}'><b>주의 {mid}개</b></span>" if mid else
               f"<span style='color:{T('success')}'><b>모두 괜찮음</b></span>") if F else ""
        hd = QLabel(f"<b>전체 모양 검사</b> &nbsp;{tag} &nbsp;<span style='color:{T('muted')}'>계정 하나하나가 아니라 팀 전체를 "
                    f"한꺼번에 본 모양 · 앞으로 30일</span>")
        hd.setTextFormat(Qt.RichText)
        hd.setWordWrap(True)
        v.addWidget(hd)
        if not F:
            m = QLabel("앞으로 30일 시간표가 거의 없어서 아직 볼 수 없어요.")
            m.setObjectName("hintBox")
            v.addWidget(m)
            return w
        grid = QWidget()
        gl = FlowLayout(grid, spacing=px(8))
        for f in F:
            ok = f["lvl"] == "ok"
            col = T("success") if ok else T("warn")
            card = QFrame()
            card.setObjectName("shpCard")
            card.setStyleSheet(f"QFrame#shpCard {{ background:{T('surface')}; border:1px solid {T('line')}; "
                               f"border-left:4px solid {col}; border-radius:8px; }}")
            card.setMinimumWidth(px(420))
            card.setMaximumWidth(px(620))
            cv = QVBoxLayout(card)
            cv.setContentsMargins(px(12), px(8), px(12), px(8))
            cv.setSpacing(px(4))
            t = QLabel(f"{'🟢 괜찮음' if ok else '🟡 주의'} &nbsp;<b>{html.escape(f['title'])}</b>")
            t.setTextFormat(Qt.RichText)
            cv.addWidget(t)
            dt = QLabel(f["detail"])
            dt.setWordWrap(True)
            dt.setStyleSheet(f"color:{T('ink2')};")
            cv.addWidget(dt)
            if f.get("chart"):
                cv.addWidget(ShapeChart(f["chart"]))
            if f.get("note"):
                n = muted(f["note"])
                n.setWordWrap(True)
                cv.addWidget(n)
            gl.addWidget(card)
        v.addWidget(grid)
        return w

    def _recheck(self) -> None:
        self.msg = ""
        self.refresh(force=True)

    def _card(self, f: dict, R: dict) -> QFrame:
        col = T("danger") if f["lvl"] == "high" else T("warn")
        card = QFrame()
        card.setObjectName("patCard")
        card.setStyleSheet(f"QFrame#patCard {{ background:{T('surface')}; border:1px solid {T('line')}; "
                           f"border-left:4px solid {col}; border-radius:8px; }}")
        v = QVBoxLayout(card)
        v.setContentsMargins(px(14), px(10), px(14), px(10))
        v.setSpacing(px(4))
        hd = QLabel(f"<span style='color:{col}'><b>{'위험' if f['lvl'] == 'high' else '주의'}</b></span> &nbsp;"
                    f"<b>{' + '.join(C.key_name(k) for k in f['keys'])}</b> · {html.escape(f['title'])}")
        hd.setTextFormat(Qt.RichText)
        v.addWidget(hd)
        dt = QLabel(f["detail"])
        dt.setWordWrap(True)
        dt.setStyleSheet(f"color:{T('ink2')};")
        v.addWidget(dt)
        for i, k in enumerate(f["keys"]):
            lab = QHBoxLayout()
            name = muted(f"{C.key_name(k)} · 초록 = 접속, 빨강 = 종료, 테두리 = 걸린 것")
            lab.addWidget(name, 1)
            if i == 0:
                lab.addWidget(muted("0시 ─ 6 ─ 12 ─ 18 ─ 24시"))
            v.addLayout(lab)
            v.addWidget(PatStrip(R["S"].get(k, []), f["hits"]))
        btns = QHBoxLayout()
        btns.setSpacing(px(6))
        for k in f["keys"]:
            if k in R["follow"]:
                btns.addWidget(muted(f"{C.key_name(k)}: 파티 중이라 파티 기준을 따라가요 (파티에서 조정)"))
            elif self.tab.admin:
                mode = "time" if f["kind"] == "pair" else C.mode_for(R, k)
                btns.addWidget(button(f"{C.key_name(k)} 다시 섞기", "primary",
                                      lambda _=False, kk=k, mm=mode: self._mix(kk, mm),
                                      "이 계정의 내일부터 세션 시각을 랜덤으로 바꿔요 (되돌리기 가능)"))
        btns.addStretch(1)
        v.addLayout(btns)
        return card

    def _history(self) -> QWidget:
        backs = (self.tab.data or {}).get("backups") or []
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, px(6), 0, 0)
        v.setSpacing(px(4))
        mine = [b for b in backs if str(b.get("note", "")).startswith(C.RESHUFFLE_NOTE)]
        if not mine:
            w.hide()
            return w
        v.addWidget(QLabel("<b>다시 섞은 기록</b>"))
        for b in mine:
            row = QHBoxLayout()
            lab = QLabel(f"{html.escape(str(b.get('note', '')))} &nbsp;<span style='color:{T('muted')}'>"
                         f"{html.escape(str(b.get('made_at', ''))[5:16].replace('T', ' '))}</span>")
            lab.setTextFormat(Qt.RichText)
            lab.setWordWrap(True)
            row.addWidget(lab, 1)
            if self.tab.admin:
                if backs and b is backs[0]:
                    row.addWidget(button("되돌리기", "", self._undo, "이 다시 섞기 전 시간표로 돌려놔요"))
                else:
                    row.addWidget(muted("그 뒤에 시간표가 또 바뀌어서, 최근 것부터 되돌려야 해요"))
            v.addLayout(row)
        return w

    def _mix(self, key: str, mode: str) -> None:
        tab = self.tab
        if self._busy or tab.S is None:
            return
        tmr = E.fmt_date(E.kst_now_ms() + DAY)
        what = {"time": "접속·종료 시각", "dur": "가동 시간", "both": "접속·종료 시각과 가동 시간"}[mode]
        if QMessageBox.question(self, "다시 섞기",
                                f"{C.key_name(key)}의 내일({tmr})부터 세션 {what}을 랜덤으로 바꿀까요?\n"
                                "원본 시간표가 바뀌어요. 실행 전 시간표는 백업해 두고 [되돌리기]로 돌릴 수 있어요.") != QMessageBox.Yes:
            return
        d = tab.data or {}
        sched, S = d.get("sched") or {}, tab.S
        settings = d.get("settings") or {}
        actor = tab.repo.actor or ""
        at = E.kst_now().strftime("%Y-%m-%d %H:%M")

        def work():
            new, total, changed = C.reshuffle(sched, S, key, tmr, mode, settings)
            if not total:
                raise RepoError("내일부터 일정이 없어요.")
            note = f"{C.RESHUFFLE_NOTE}: {C.key_name(key)} {tmr[5:]}부터 {total}개 중 {changed}개 시각 바꿈"
            if changed:
                tab.repo.save_schedule(new, note, {"kind": "reshuffle", "at": at, "by": actor, "note": note, "key": key})
            return total, changed

        def done(res) -> None:
            self._busy = False
            total, changed = res
            self.msg = (f"{C.key_name(key)}: 내일부터 {total}개 세션 중 {changed}개 시각을 바꿨어요. 다시 검사한 결과가 아래에 있어요."
                        if changed else f"{C.key_name(key)}: 조건(간격·가동 시간)을 지키면서 바꿀 수 있는 세션이 없었어요. 그대로예요.")
            tab.changed.emit()
            reload_async(tab)

        def fail(e) -> None:
            self._busy = False
            if not isinstance(e, RepoError):
                logsetup.log.exception("다시 섞기 실패", exc_info=e)
            QMessageBox.warning(self, "다시 섞기", f"바꾸지 못했어요: {e}")
        self._busy = True
        bg().run(tab.repo, work, done, fail)

    def _undo(self) -> None:
        tab = self.tab
        backs = (tab.data or {}).get("backups") or []
        if not backs:
            return
        if QMessageBox.question(self, "되돌리기", f"이 실행 전으로 시간표를 돌려놓을까요?\n\n{backs[0].get('note', '')}") \
                != QMessageBox.Yes:
            return

        def done(_n) -> None:
            self.msg = "되돌렸어요. 원래 시간표로 돌아갔어요."
            tab.changed.emit()
            reload_async(tab)

        def fail(e) -> None:
            QMessageBox.warning(self, "되돌리기", str(e))
        bg().run(tab.repo, tab.repo.undo_schedule, done, fail)
