"""시간표: 기존 관제탑의 '오늘 일정 (파티 포함)'과 '고정 시간표 짜기'를 옮긴 메뉴.

- 계산은 acctmgr/schedule.py (기존 관제탑 코드를 그대로 옮긴 것, 결과가 같아야 함).
- 팀마다 시간표 한 벌 (서버 team_schedules). 원본 시간표는 바꾸지 않고, 파티는 보여 줄 때만 끼워 넣는다.
- 사용 체크가 꺼진 번호·군은 오늘 일정·파티 계산·시간표 짜기에서 빠진다 (번호순 화면에서는 '⏸️ 시간표 제외'로 자리만 지킴).
- 보기는 팀 사람 모두, 바꾸기(파티·기준·사용 체크·시간표 짜기·되돌리기)는 관리자만.
"""
from __future__ import annotations

import copy
import html
import random
import secrets
from datetime import datetime, timedelta

from PySide6.QtCore import QDate, QDateTime, Qt, QTime, QTimer, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDateEdit, QDateTimeEdit, QDialog, QDialogButtonBox,
    QDoubleSpinBox, QFormLayout, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMessageBox, QRadioButton, QScrollArea, QSpinBox, QStackedWidget, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from .. import logsetup
from .. import schedule as E
from ..db import RepoError
from . import sheet as _sheet
from .bg import bg, reload_async
from .charimg import images
from .pcboard import PcBoard, fit_box, pc_tab_allowed
from .schedlines import CATCH_ORDERS, best_sessions, card_key, catchup_plan, late_counts, pc_lines
from .schedviews import PatternView, WeekView
from .tasks import TaskPanel
from .common import (
    FlowLayout, StatCard, T, block, button, group, muted, page_header, px, style_table, wheel_only_when_focused,
)

DAY = E.DAY_MS
H = E.PT_H
M = E.PT_M
STATUS_TEXT = {"wait": "대기", "on": "🟢 접속중", "done": "종료"}
TODAY_SORTS = ["번호순", "접속 시각순", "종료 시각순", "남은 시간순", "상태순 (접속중 먼저)", "가동 시간 긴 순", "파티끼리"]
EXCLUDED = "⏸️ 시간표 제외"
SETTING_KEYS = ("opMin", "opMax", "restOn", "restMin", "restMax", "swOn", "swMin", "swMax", "spMin",
                "traitOn", "ovOn", "ovPct", "irOn", "irPct")
REST_WARN = ("⚠ 캐릭터 휴식이 켜져 있으면 번호마다 휴식 습관이 안 쓰여서, 모든 번호가 하루에 한 번씩 조금씩 당겨지며 켜는 "
             "계단 모양이 돼요. 끄는 걸 권해요 (꺼도 최소 8시간은 지켜요).")


def team_tid(repo) -> str:
    """성향 뽑기용 팀 이름 (기존 관제탑과 같게: 타문팀 = 't1')"""
    return "t%s" % (getattr(repo, "team_id", None) or 1)


def run_extra(st: dict) -> str:
    """결과 요약 끝에 붙일 말: 성향 · 겹침 · 변칙"""
    out = []
    if st.get("trait"):
        out.append("번호마다 성향 적용")
    if st.get("ov") is not None:
        out.append(f"일부러 남긴 겹침 {st['ov']}곳")
    if st.get("ir") is not None:
        out.append("가끔 변칙 " + " · ".join(f"{E.IR_NAMES[k]} {st['ir'].get(k, 0)}" for k in ("short", "skip", "split")))
    return (", " + ", ".join(out)) if out else ""


# ---------------------------------------------------------------- 작은 도구
def hm_of(ms: int) -> str:
    return E.local_dt(ms).strftime("%H:%M")


def dur_text(ms: float) -> str:
    m = max(0, int(round(ms / M)))
    h, mm = divmod(m, 60)
    if h and mm:
        return f"{h}시간 {mm}분"
    return f"{h}시간" if h else f"{mm}분"


def kst_qdate(days: int = 0) -> QDate:
    d = E.kst_now() + timedelta(days=days)
    return QDate(d.year, d.month, d.day)


def qdate_str(q: QDate) -> str:
    return q.toString("yyyy-MM-dd")


def str_qdate(s: str) -> QDate:
    return QDate.fromString(s, "yyyy-MM-dd")


def item(text: str, tip: str = "", center: bool = False, color: str = "", bold: bool = False) -> QTableWidgetItem:
    it = QTableWidgetItem(text)
    it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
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


def make_table(cols: list[str]) -> QTableWidget:
    t = QTableWidget(0, len(cols))
    t.setHorizontalHeaderLabels(cols)
    t.verticalHeader().setVisible(False)
    style_table(t)
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.setSelectionMode(QAbstractItemView.SingleSelection)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
    t.horizontalHeader().setStretchLastSection(True)
    return t


def chip_bar(names: list[str], on_change) -> tuple[QWidget, QButtonGroup]:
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
    row.addStretch(1)
    grp.button(0).setChecked(True)
    grp.idClicked.connect(lambda _i: on_change())
    return w, grp


def date_edit(q: QDate) -> QDateEdit:
    e = QDateEdit(q)
    e.setCalendarPopup(True)
    e.setDisplayFormat("yyyy-MM-dd (ddd)")
    wheel_only_when_focused(e)
    return e


def spin(lo, hi, val, suffix="", dec=None) -> QSpinBox | QDoubleSpinBox:
    s = QDoubleSpinBox() if dec is not None else QSpinBox()
    if dec is not None:
        s.setDecimals(dec)
        s.setSingleStep(0.5)
    s.setRange(lo, hi)
    s.setValue(val)
    if suffix:
        s.setSuffix(suffix)
    s.setMaximumWidth(px(130))
    wheel_only_when_focused(s)
    return s


def party_member_text(P: dict) -> str:
    return ", ".join(P.get("members") or [])


def party_basis_text(P: dict) -> str:
    return f"기준 계정 {P.get('leader') or '?'}" if P.get("basis") == "leader" else "파티용 랜덤"


def party_period_text(P: dict) -> str:
    return f"{P.get('from') or '?'} ~ {P.get('until') or '해제할 때까지'}"


def party_off_text(P: dict) -> str:
    return f"{P.get('offMin', 15)}~{P.get('offMax', 60)}분"


# ================================================================ 메뉴
class ScheduleTab(QWidget):
    changed = Signal()

    def __init__(self, repo):
        super().__init__()
        self.setObjectName("page")
        self.repo = repo
        self.data: dict | None = None
        self.S: E.Schedule | None = None
        self.pcs: dict[int, str] = {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 24, 28, 20)
        lay.setSpacing(12)
        lay.addWidget(page_header("시간표", "고정 시간표에 파티를 맞춘 오늘 일정과 시간표 짜기 (시각은 모두 한국 시간)"))
        # 왼쪽: 메뉴(칩) + 고른 화면 / 오른쪽: 처리할 일 (기존 관제탑처럼)
        body = QHBoxLayout()
        body.setSpacing(px(14))
        left = QVBoxLayout()
        left.setSpacing(10)
        top = QHBoxLayout()
        top.setSpacing(8)
        bar, self.view_group = chip_bar(["오늘 일정", "주간 일정", "PC 현황판", "파티", "패턴 점검", "시간표 짜기"], self._switch)
        if pc_tab_allowed(repo):
            # PC 조종 탭이 있는 사람은 PC 현황판이 PC 조종 [시간표만 / 같이 보기]로 합쳐져 있음 (같은 판이 두 군데 없게)
            self.view_group.button(2).hide()
        top.addWidget(bar, 1)
        self.task_btn = button("처리할 일", "chip")
        self.task_btn.setCheckable(True)
        self.task_btn.setToolTip("오른쪽 '처리할 일' 칸 보이기 · 숨기기 (이 PC에 기억해요)")
        top.addWidget(self.task_btn)
        left.addLayout(top)
        self.empty_hint = QLabel("아직 이 팀 시간표가 없어요. 관리자가 시간표를 넣으면 여기에 보여요.")
        self.empty_hint.setObjectName("hintBox")
        self.empty_hint.setWordWrap(True)
        self.empty_hint.setVisible(False)
        left.addWidget(self.empty_hint)
        self.stack = QStackedWidget()
        self.today = TodayView(self)
        self.week = WeekView(self)
        self.board = BoardView(self)
        self.party = PartyView(self)
        self.pattern = PatternView(self)
        self.gen = GenView(self)
        self.views = (self.today, self.week, self.board, self.party, self.pattern, self.gen)
        for v in self.views:
            self.stack.addWidget(v)
        left.addWidget(self.stack, 1)
        body.addLayout(left, 1)
        self.tasks = TaskPanel(self)
        self.tasks.setFixedWidth(px(410))
        body.addWidget(self.tasks)
        lay.addLayout(body, 1)
        opened = _sheet.settings().value("task_panel_open", "1") != "0"
        self.task_btn.setChecked(opened)
        self.tasks.setVisible(opened)
        self.task_btn.toggled.connect(self._task_toggled)

    def _task_toggled(self, on: bool) -> None:
        _sheet.settings().setValue("task_panel_open", "1" if on else "0")
        self.tasks.setVisible(on)
        if on:
            self.tasks.refresh()

    # ----- 처리할 일 칸이 부르는 것
    def task_pcs(self) -> list:
        return self.board.pcs

    def task_accs(self) -> dict:
        return self.board.accs

    def checks_changed(self) -> None:
        self.board.refresh()

    # ----- 메인 창과 약속한 것: fetch(뒤에서 읽기) → show_data(그리기), restyle
    @property
    def admin(self) -> bool:
        return bool(self.repo.me.is_admin)

    def fetch(self):
        pcs = self.repo.list_pcs()
        try:
            accs = {a.id: a for a in self.repo.list_accounts()}
        except RepoError as e:
            logsetup.log.warning("시간표 현황판: 계정 읽기 실패: %s", e)
            accs = {}
        try:
            checks = self.repo.load_schedule_checks()
        except (AttributeError, RepoError) as e:
            logsetup.log.warning("처리 체크 읽기 실패: %s", e)
            checks = None
        return (self.repo.load_schedule(), {p.no: p.name for p in pcs}, pcs, accs) + BoardView.fetch_live(self.repo) + (checks,)

    def refresh(self) -> None:
        self.show_data(self.fetch())

    def show_data(self, data) -> None:
        self.data, self.pcs = data[:2]
        d = self.data
        self.S = E.Schedule(d.get("sched") or {}, d.get("use_check") or {}, d.get("parties") or [], d.get("settings") or {},
                            seed_nums=[str(n) for n in self.pcs])
        self.empty_hint.setVisible(not (d.get("sched") or {}))
        if len(data) > 2:
            self.board.set_data(*data[2:6])
            if data[6] is not None:
                self.tasks.checks = dict(data[6])
        for v in self.views:
            v.refresh()
        self.tasks.refresh()

    def restyle(self) -> None:
        if self.S is not None:
            for v in self.views:
                v.refresh()
            self.tasks.setFixedWidth(px(410))
            self.tasks._sig = None
            self.tasks.refresh()

    def _switch(self) -> None:
        self.stack.setCurrentIndex(self.view_group.checkedId())

    # ----- 공통
    def pc_label(self, n: int) -> str:
        name = self.pcs.get(int(n), "")
        return f"{n}. {name}" if name else str(n)

    def numbers(self) -> list[int]:
        """보여 줄 번호: 시간표에 있는 번호 + 사용 체크에 있는 번호 + 작업장 컴퓨터 번호"""
        s = set(self.S.all_nums()) if self.S else set()
        for k in ((self.data or {}).get("use_check") or {}):
            if str(k).isdigit():
                s.add(int(k))
        return sorted(s)

    def save_part(self, field: str, value, note: str) -> None:
        """사용 체크 · 기준 · 파티 저장 (뒤에서) → 다시 읽기"""
        def done(_r) -> None:
            self.changed.emit()
            reload_async(self)

        def fail(e) -> None:
            QMessageBox.warning(self, "저장 안 됨", str(e))
            reload_async(self)
        bg().run(self.repo, lambda: self.repo.set_schedule_part(field, value, note), done, fail)


# ================================================================ 오늘 일정
class TodayView(QWidget):
    COLS = ["번호", "군", "구분", "접속", "종료", "가동", "상태", "남은 시간", "파티"]

    def __init__(self, tab: ScheduleTab):
        super().__init__()
        self.tab = tab
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        top = QWidget()
        row = FlowLayout(top, spacing=8)
        self.date = date_edit(kst_qdate())
        self.date.dateChanged.connect(self.refresh)
        row.addWidget(group(button("◀", "zoom", lambda: self._move(-1), "하루 전"), self.date,
                            button("▶", "zoom", lambda: self._move(1), "하루 뒤"),
                            button("오늘", "", lambda: self.date.setDate(kst_qdate()), "오늘(한국 시간)로")))
        self.sort = QComboBox()
        self.sort.addItems(TODAY_SORTS)
        self.sort.setToolTip("남은 시간순 = 곧 접속·종료할 것부터 (끝난 세션은 맨 뒤)\n"
                             "상태순 = 접속중 → 대기 → 종료, 그 안에서는 남은 시간순\n고른 정렬은 이 PC에 기억해요")
        try:
            self.sort.setCurrentIndex(min(len(TODAY_SORTS) - 1, max(0, int(_sheet.settings().value("today_sort", 0)))))
        except (TypeError, ValueError):
            pass
        self.sort.currentIndexChanged.connect(self._sort_changed)
        self.grp = QComboBox()
        self.grp.addItems(["A·B군", "A군", "B군"])
        self.grp.currentIndexChanged.connect(self.refresh)
        row.addWidget(group("정렬", self.sort, "군", self.grp))
        stat_bar, self.status_group = chip_bar(["전체", "접속중", "대기", "종료"], self.refresh)
        row.addWidget(stat_bar)
        row.addWidget(button("🧭 다 꺼졌을 때 할 일", "", self._catchup,
                             "모든 PC가 꺼져 있을 때, 고른 시각부터 무엇을 어떤 순서로 켤지 알려 줘요\n"
                             "(너무 늦은 건 건너뛰고, 아직 남은 건 차례대로 켜기)"))
        lay.addWidget(top)
        cards = QHBoxLayout()
        cards.setSpacing(10)
        self.c_all, self.c_on = StatCard("전체 세션"), StatCard("접속중", "success")
        self.c_wait, self.c_done = StatCard("대기", "accent"), StatCard("종료")
        for c in (self.c_all, self.c_on, self.c_wait, self.c_done):
            cards.addWidget(c)
        cards.addStretch(1)
        lay.addLayout(cards)
        self.table = make_table(self.COLS)
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        lay.addWidget(self.table, 1)
        self.note = muted("⏮️ 전일 = 어제 시작해서 오늘로 넘어온 세션, 📅 오늘 = 오늘 시작하는 세션 · "
                          "🤝 = 파티로 맞춘 세션 · 남은 시간은 30초마다 바뀌어요")
        self.note.setWordWrap(True)
        lay.addWidget(self.note)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(30000)

    def _move(self, n: int) -> None:
        self.date.setDate(self.date.date().addDays(n))

    def _sort_changed(self, i: int) -> None:
        _sheet.settings().setValue("today_sort", i)
        self.refresh()

    def _catchup(self) -> None:
        if self.tab.S is None:
            return
        dlg = getattr(self, "_catch_dlg", None)
        if dlg is None:
            dlg = self._catch_dlg = CatchUpDialog(self.tab, self)
        dlg.reset_now()
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def _tick(self) -> None:
        if self.isVisible() and self.tab.S is not None:
            self.refresh()

    def rows(self, now_ms: int | None = None) -> list[dict]:
        """화면에 보일 세션 (군 필터까지, 상태 필터 전)"""
        S = self.tab.S
        if S is None:
            return []
        groups = [("A", "B"), ("A",), ("B",)][self.grp.currentIndex()]
        now_ms = E.kst_now_ms() if now_ms is None else now_ms
        return S.today(qdate_str(self.date.date()), now_ms, groups)

    def refresh(self) -> None:
        S = self.tab.S
        if S is None:
            return
        picked = qdate_str(self.date.date())
        now_ms = E.kst_now_ms()
        rows = self.rows(now_ms)
        n = {k: sum(1 for r in rows if r["status"] == k) for k in ("on", "wait", "done")}
        self.c_all.set(len(rows))
        self.c_on.set(n["on"])
        self.c_wait.set(n["wait"])
        self.c_done.set(n["done"])
        want = [None, "on", "wait", "done"][max(0, self.status_group.checkedId())]
        shown = [r for r in rows if want is None or r["status"] == want]
        mode = self.sort.currentIndex()

        def left_ms(r):     # 다음에 바뀔 때까지 (대기 → 접속까지, 접속중 → 종료까지, 종료 → 맨 뒤)
            return r["start"] - now_ms if r["status"] == "wait" else r["end"] - now_ms if r["status"] == "on" else 10 ** 15
        st_rank = {"on": 0, "wait": 1, "done": 2}
        if mode == 1:
            shown.sort(key=lambda r: (r["start"], r["acct"], r["grp"]))
        elif mode == 2:
            shown.sort(key=lambda r: (r["end"], r["acct"], r["grp"]))
        elif mode == 3:
            shown.sort(key=lambda r: (left_ms(r), r["acct"], r["grp"]))
        elif mode == 4:
            shown.sort(key=lambda r: (st_rank[r["status"]], left_ms(r), r["acct"], r["grp"]))
        elif mode == 5:
            shown.sort(key=lambda r: (-(r["end"] - r["start"]), r["acct"], r["grp"]))
        elif mode == 6:
            shown.sort(key=lambda r: (r["party"] == "", r["party"], r["start"], r["acct"], r["grp"]))
        lines: list = list(shown)
        if mode == 0 and want is None:
            # 번호순: 시간표에서 빠진 번호도 자리를 지켜 흐리게 (뒷번호가 앞으로 당겨지지 않게)
            off = [a for a in self.tab.numbers() if not S.is_used(a, "A") and not S.is_used(a, "B")]
            for a in off:
                lines.append({"excluded": a})
            lines.sort(key=lambda r: r["excluded"] if "excluded" in r else r["acct"])   # 안정 정렬: 같은 번호 안 순서는 그대로
        t = self.table
        t.setRowCount(len(lines))
        faint, muted_c = T("faint"), T("muted")
        colors = {"on": T("success"), "wait": T("accent_text"), "done": muted_c}
        for i, r in enumerate(lines):
            if "excluded" in r:
                a = r["excluded"]
                vals = [self.tab.pc_label(a), "", EXCLUDED, "", "", "", "", "", ""]
                for c, v in enumerate(vals):
                    t.setItem(i, c, item(v, "사용 체크가 꺼져 있어서 시간표에서 빠진 번호예요", color=faint))
                continue
            s, e = r["start"], r["end"]
            st = r["status"]
            left = ""
            if st == "wait":
                left = "접속까지 " + dur_text(s - now_ms)
            elif st == "on":
                left = "종료까지 " + dur_text(e - now_ms)
            start_t = ("전일 " if r["carry"] else "") + hm_of(s)
            end_t = ("익일 " if E.fmt_date(e) > picked else "") + hm_of(e)
            vals = [self.tab.pc_label(r["acct"]), r["grp"], "⏮️ 전일" if r["carry"] else "📅 오늘", start_t, end_t,
                    dur_text(e - s), STATUS_TEXT[st], left, ("🤝 " + r["party"]) if r["party"] else ""]
            for c, v in enumerate(vals):
                it = item(v, center=c in (1, 6))
                if c == 6:
                    it.setForeground(QColor(colors[st]))
                    if st == "on":
                        f = QFont()
                        f.setBold(True)
                        it.setFont(f)
                if st == "done" and c != 6:
                    it.setForeground(QColor(muted_c))
                t.setItem(i, c, it)
        t.resizeColumnsToContents()


# ================================================================ 다 꺼졌을 때 할 일
class CatchUpDialog(QDialog):
    """모든 PC가 꺼져 있을 때, 고른 시각부터 무엇을 어떤 순서로 켤지 (보기만, 아무것도 바꾸지 않음)."""

    def __init__(self, tab: ScheduleTab, parent=None):
        super().__init__(parent)
        self.tab = tab
        self.setWindowTitle("다 꺼졌을 때 할 일")
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        self.setWindowFlag(Qt.WindowMaximizeButtonHint, True)
        self.resize(px(1080), px(720))
        st = _sheet.settings()

        def val(key, default, cast):
            try:
                return cast(st.value(key, default))
            except (TypeError, ValueError):
                return default
        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        hint = QLabel("모든 PC가 꺼져 있다고 보고, 고른 시각부터 할 일을 순서대로 보여 줘요. "
                      "그 시각에 접속해 있어야 하는 계정 중 남은 시간이 넉넉한 것만 차례대로 켜고, 너무 늦은 건 건너뛰어요. "
                      "종료 시각은 시간표 그대로예요 (보기만 하고 시간표는 바꾸지 않아요).")
        hint.setObjectName("hintBox")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        top = QWidget()
        row = FlowLayout(top, spacing=8)
        self.when = QDateTimeEdit()
        self.when.setCalendarPopup(True)
        self.when.setDisplayFormat("yyyy-MM-dd (ddd) HH:mm")
        wheel_only_when_focused(self.when)
        self.when.dateTimeChanged.connect(self.refresh)
        row.addWidget(group("기준 시각", self.when, button("지금", "", self.reset_now, "지금(한국 시간)으로")))
        self.skip_h = spin(0, 12, val("catch_skip_h", 3.0, float), "시간", dec=1)
        self.skip_h.setToolTip("켤 차례가 왔을 때 종료까지 이보다 적게 남았으면 켜지 않고 건너뛰어요")
        self.gap_m = spin(1, 30, val("catch_gap_m", 2, int), "분")
        self.gap_m.setToolTip("한 대 켜고 다음 대를 켤 때까지 간격. 시간표대로 접속할 시각과도 이만큼 비켜요")
        self.order = QComboBox()
        self.order.addItems(list(CATCH_ORDERS))
        self.order.setCurrentIndex(min(len(CATCH_ORDERS) - 1, max(0, val("catch_order", 0, int))))
        self.order.setToolTip("원래 접속 시각순 = 원래 먼저 켜져 있어야 했던 것부터\n"
                              "남은 시간 많은 순 = 오래 켜 둘 수 있는 것부터\n같은 파티는 어느 순서든 붙여서 켜요")
        self.ahead_h = spin(0, 24, val("catch_ahead_h", 3, int), "시간")
        self.ahead_h.setToolTip("기준 시각부터 이 시간 안에 시간표대로 접속할 것도 같이 보여 줘요")
        row.addWidget(group("남은 시간이", self.skip_h, "안 되면 건너뜀"))
        row.addWidget(group("켜는 간격", self.gap_m))
        row.addWidget(group("순서", self.order))
        row.addWidget(group("예정 접속도", self.ahead_h, "앞까지"))
        for w in (self.skip_h, self.gap_m, self.ahead_h):
            w.valueChanged.connect(self._changed)
        self.order.currentIndexChanged.connect(self._changed)
        lay.addWidget(top)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        f = self.summary.font()
        f.setBold(True)
        self.summary.setFont(f)
        lay.addWidget(self.summary)
        self.table = make_table(["순서", "시각", "번호", "군", "할 일", "자세히", "파티"])
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        lay.addWidget(self.table, 3)
        self.skip_title = QLabel()
        self.skip_title.setObjectName("muted")
        lay.addWidget(self.skip_title)
        self.skip_table = make_table(["번호", "군", "원래 시간", "건너뛰는 까닭", "다음 접속", "파티"])
        self.skip_table.setSelectionMode(QAbstractItemView.NoSelection)
        lay.addWidget(self.skip_table, 2)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.button(QDialogButtonBox.Close).setText("닫기")
        bb.rejected.connect(self.close)
        lay.addWidget(bb)

    def reset_now(self) -> None:
        n = E.kst_now()
        self.when.setDateTime(QDateTime(QDate(n.year, n.month, n.day), QTime(n.hour, n.minute)))
        self.refresh()

    def _changed(self) -> None:
        st = _sheet.settings()
        st.setValue("catch_skip_h", self.skip_h.value())
        st.setValue("catch_gap_m", self.gap_m.value())
        st.setValue("catch_ahead_h", self.ahead_h.value())
        st.setValue("catch_order", self.order.currentIndex())
        self.refresh()

    def t_ms(self) -> int:
        return int(E.abs_ms(self.when.dateTime().toString("yyyy-MM-ddTHH:mm")))

    @staticmethod
    def _when(ms: int, base_day: str) -> str:
        d = E.fmt_date(ms)
        pre = "" if d == base_day else ("내일 " if d > base_day else "어제 ")
        return pre + hm_of(ms)

    def refresh(self) -> None:
        S = self.tab.S
        if S is None:
            return
        t = self.t_ms()
        base = E.fmt_date(t)
        gap = self.gap_m.value() * M
        P = catchup_plan(S, t, self.skip_h.value() * H, gap, self.ahead_h.value() * H, self.order.currentIndex())
        now, skip, plan, steps = P["now"], P["skip"], P["plan"], P["steps"]
        parts = []
        if now:
            parts.append(f"지금 켤 것 {len(now)}대 ({self._when(now[0]['at'], base)} ~ {self._when(now[-1]['at'], base)}, "
                         f"{self.gap_m.value()}분 간격)")
        else:
            parts.append("지금 바로 켤 것은 없어요")
        parts.append(f"건너뜀 {len(skip)}개")
        if self.ahead_h.value():
            parts.append(f"그 뒤 {self.ahead_h.value()}시간 안 예정 접속 {len(plan)}개")
        self.summary.setText(" · ".join(parts))
        tb = self.table
        tb.setRowCount(len(steps))
        ok, acc, muted_c = T("success"), T("accent_text"), T("muted")
        k = 0
        for i, r in enumerate(steps):
            s, e, at = r["start"], r["end"], r["at"]
            if r["kind"] == "now":
                k += 1
                late = at - s
                what, color = "▶ 지금 켜기", ok
                detail = (f"원래 {self._when(s, base)} ({dur_text(late)} 늦음) · 종료 {self._when(e, base)} · "
                          f"켜면 {dur_text(e - at)}")
                no = str(k)
            else:
                what, color = "⏰ 시간표대로 접속", acc
                detail = f"종료 {self._when(e, base)} ({dur_text(e - s)} 가동)"
                no = ""
            vals = [no, self._when(at, base), self.tab.pc_label(r["acct"]), r["grp"], what, detail,
                    ("🤝 " + r["party"]) if r["party"] else ""]
            for c, v in enumerate(vals):
                it = item(v, center=c in (0, 1, 3), bold=(c == 4 and r["kind"] == "now"))
                if c == 4:
                    it.setForeground(QColor(color))
                elif r["kind"] == "plan" and c not in (2, 6):
                    it.setForeground(QColor(muted_c))
                tb.setItem(i, c, it)
        tb.resizeColumnsToContents()
        self.skip_title.setText(f"✕ 건너뛰는 것 {len(skip)}개 — 켜지 말고 다음 접속 때 시간표대로 켜요" if skip
                                else "✕ 건너뛰는 것 없음")
        st = self.skip_table
        st.setRowCount(len(skip))
        warn = T("warn")
        for i, r in enumerate(skip):
            s, e = r["start"], r["end"]
            if r["why"] == "pc":
                why = "같은 PC의 다른 군이 더 오래 남아서 그쪽을 켜요"
            else:
                why = f"켤 차례({self._when(r['at'], base)})에 종료까지 {dur_text(max(0, e - r['at']))}밖에 안 남음"
            nx = r.get("next")
            nx_t = (f"{self._when(nx['start'], base)} (종료 {self._when(nx['end'], base)})" if nx else "3일 안에 없음")
            vals = [self.tab.pc_label(r["acct"]), r["grp"], f"{self._when(s, base)} ~ {self._when(e, base)}", why, nx_t,
                    ("🤝 " + r["party"]) if r["party"] else ""]
            for c, v in enumerate(vals):
                it = item(v, center=c == 1)
                if c == 3:
                    it.setForeground(QColor(warn))
                st.setItem(i, c, it)
        st.resizeColumnsToContents()


# ================================================================ PC 현황판
class BoardView(QWidget):
    """PC 현황판: 컴퓨터마다 카드 (자리 캐릭터 + 오늘 시간표). PC 조종 현황판과 같은 카드, 여기서는 보기만.
    시간표상 지금 접속할 시간이면 초록 카드, 아니면 어둡게. 20초마다 다시 그린다 (실행기 상태는 아래 상세에만)."""

    STATUS = [None, "on", "off", "late"]

    def __init__(self, tab: ScheduleTab):
        super().__init__()
        self.tab = tab
        self.repo = tab.repo
        # PcBoard가 읽는 것 (PC 조종 탭과 같은 이름)
        self.pcs: list = []
        self.accs: dict = {}
        self.agents: dict = {}
        self.agents_known = False
        self.commands: dict = {}
        self.checked: set = set()
        self.current_pc = None
        self.best: dict = {}
        self.now_ms = 0
        self.groups = ("A", "B")
        self.late: dict = {}
        self._ticking = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        top = QWidget()
        row = FlowLayout(top, spacing=8)
        self.grp = QComboBox()
        self.grp.addItems(["A·B군", "A군", "B군"])
        self.grp.currentIndexChanged.connect(self.refresh)
        wheel_only_when_focused(self.grp)
        stat_bar, self.status_group = chip_bar(["전체", "접속할 시간", "접속할 시간 아님", "처리 지연"], self.refresh)
        self.cols = QComboBox()
        self.cols.addItem("자동", 0)
        for n in range(2, 11):
            self.cols.addItem(f"{n}개", n)
        try:
            want = int(_sheet.settings().value("sched_board_cols", 0) or 0)
        except (TypeError, ValueError):
            want = 0
        self.cols.setCurrentIndex(max(0, self.cols.findData(want)))
        self.cols.currentIndexChanged.connect(self._set_cols)
        wheel_only_when_focused(self.cols)
        self.cols.setToolTip("현황판 한 줄에 카드를 몇 개씩 놓을지 (자동 = 창에 들어가는 만큼). 이 PC에 기억해요")
        self.board = PcBoard(self, mode="schedule")
        self.board.fixed_cols = self.cols.currentData() or 0
        self.fit = fit_box(self.board, "sched_board_fit")
        row.addWidget(group("한 줄에", self.cols, self.fit))
        row.addWidget(group("군", self.grp))
        row.addWidget(stat_bar)
        lay.addWidget(top)
        self.legend = QLabel()
        self.legend.setTextFormat(Qt.RichText)
        self.legend.setWordWrap(True)
        lay.addWidget(self.legend)
        lay.addWidget(self.board, 1)
        self.detail = QLabel("카드를 누르면 그 컴퓨터의 오늘 일정과 자리 계정이 여기에 보여요.")
        self.detail.setObjectName("hintBox")
        self.detail.setWordWrap(True)
        self.detail.setTextFormat(Qt.RichText)
        self.detail.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.detail)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(20000)

    # ----- 데이터
    @staticmethod
    def fetch_live(repo) -> tuple:
        """실행기 상태 + 바뀐 캐릭터 이미지 (뒤에서). 실행기를 못 읽으면 None (아래 상세에 실행기 상태를 안 씀)."""
        try:
            agents = repo.list_agents()
        except (AttributeError, RepoError):
            agents = None
        try:
            imgs = images().fetch(repo)
        except RepoError as e:
            logsetup.log.warning("캐릭터 이미지 읽기 실패: %s", e)
            imgs = None
        return agents, imgs

    def set_data(self, pcs, accs, agents, imgs) -> None:
        self.pcs = list(pcs)
        self.accs = accs
        self._set_live(agents, imgs)

    def _set_live(self, agents, imgs) -> None:
        if imgs is not None:
            images().apply(imgs)
        self.agents_known = agents is not None
        mine = {p.id for p in self.pcs}
        self.agents = {a.pc_id: a for a in (agents or []) if a.pc_id in mine}

    def _tick(self) -> None:
        if not self.isVisible() or self.tab.S is None or self._ticking:
            return
        self._ticking = True

        def ok(res) -> None:
            self._ticking = False
            self._set_live(*res)
            self.refresh()

        def fail(_e) -> None:
            self._ticking = False
            self.refresh()
        bg().run(self.repo, lambda: BoardView.fetch_live(self.repo), ok, fail)

    # ----- PcBoard가 부르는 것
    def sched_lines(self, pc) -> list[tuple]:
        lines = pc_lines(self.tab.S, self.best, pc.no, self.now_ms, self.groups)
        n = self.late.get(pc.no, 0)
        if n:
            lines = [("late", f"● 처리 지연 {n}건", "지난 6시간 안의 접속·종료 중 아직 [처리] 안 한 것 (오른쪽 처리할 일)")] + lines
        return lines

    def _card_check(self, _pc_id, _on) -> None:
        pass

    def _settings(self, _pc) -> None:
        pass

    def _card_pick(self, pc_id: int) -> None:
        self.current_pc = pc_id
        self._show_detail()

    def _render_board(self) -> None:
        self.refresh()

    # ----- 그리기
    def _set_cols(self, _i: int) -> None:
        n = self.cols.currentData() or 0
        _sheet.settings().setValue("sched_board_cols", n)
        self.board.set_fixed_cols(n)
        self.fit.setVisible(n > 0)

    def refresh(self) -> None:
        S = self.tab.S
        if S is None:
            return
        self.now_ms = E.kst_now_ms()
        self.best = best_sessions(S, self.now_ms)
        self.late = late_counts(S, self.tab.tasks.checks, self.now_ms)
        self.groups = [("A", "B"), ("A",), ("B",)][max(0, self.grp.currentIndex())]
        want = self.STATUS[max(0, self.status_group.checkedId())]
        counts = {"on": 0, "off": 0, "excluded": 0, "late": 0}     # 컴퓨터(카드) 수
        shown = []
        for pc in sorted(self.pcs, key=lambda p: p.no):
            ck = card_key([x for x in self.sched_lines(pc) if x[0] != "late"])
            if self.groups != ("A", "B") and ck in ("excluded", ""):
                continue      # A군·B군만 볼 때 그 군이 없는 컴퓨터는 뺌
            kind = "on" if ck == "on" else "excluded" if ck == "excluded" else "off"
            counts[kind] += 1
            late = self.late.get(pc.no, 0) > 0
            counts["late"] += late
            if want is None or want == kind or (want == "off" and kind == "excluded") or (want == "late" and late):
                shown.append(pc)
        self.board.render(shown)
        dot = lambda key, sym, text, k: f"<span style='color:{T(key)}'>{sym}</span> {text} <b>{counts[k]}</b>"
        self.legend.setText("&nbsp;&nbsp;&nbsp;".join([
            dot("success", "●", "접속할 시간", "on"), dot("muted", "○", "아님", "off"), dot("faint", "·", "시간표 제외", "excluded"),
            dot("warn", "●", "처리 지연", "late"),
        ]) + f"&nbsp;&nbsp;&nbsp;<span style='color:{T('muted')}'>· 지금 {hm_of(self.now_ms)} (한국 시간) · "
            "초록 = 접속할 시간 · 어둡게 = 아님 · 주황 = 처리 지연</span>")
        self._show_detail()

    def _show_detail(self) -> None:
        pc = next((p for p in self.pcs if p.id == self.current_pc), None)
        S = self.tab.S
        if pc is None or S is None:
            return
        today = E.fmt_date(self.now_ms)
        esc = html.escape
        parts = [f"<b>{pc.no}. {esc(pc.name)}</b>"]
        for g in ("A", "B"):
            if not S.is_used(pc.no, g):
                if g == "A":
                    parts.append(f"{g}군: {EXCLUDED}")
                continue
            rows = [r for r in S.today(today, self.now_ms, (g,)) if int(r["acct"]) == pc.no]
            if not rows and g == "B" and not S.sched_list(pc.no, g):
                continue
            ss = []
            for r in rows:
                s, e = r["start"], r["end"]
                st = {"on": "🟢 접속할 시간", "wait": "대기", "done": "끝남"}[r["status"]]
                ss.append(("전일 " if r["carry"] else "") + f"{hm_of(s)} ~ " + ("익일 " if E.fmt_date(e) > today else "")
                          + f"{hm_of(e)} ({dur_text(e - s)}) {st}"
                          + (f" 🤝 {esc(r['party'])}" if r["party"] else ""))
            parts.append(f"{g}군 오늘: " + (" / ".join(ss) if ss else "일정 없음"))
        names = []
        for i, aid in enumerate(pc.slots, start=1):
            acc = self.accs.get(aid) if aid else None
            tag = "A" if i == 1 else "B" if i == 2 else f"{i}자리"
            names.append(f"{tag}: " + (esc(f"[{acc.provider}] {acc.login_id}") if acc else ("비어 있음" if not aid else "볼 수 없는 계정")))
        parts.append("자리 계정 — " + ", ".join(names))
        ag = self.agents.get(pc.id)
        if self.agents_known:
            parts.append("실행기: " + ("없음" if ag is None else "켜짐" if ag.online else "꺼짐"))
        self.detail.setText("<br>".join(parts))


# ================================================================ 파티
class PartyView(QWidget):
    COLS = ["켜짐", "이름", "멤버", "기준", "기간", "어긋남", "함께 최소", "만든 사람"]

    def __init__(self, tab: ScheduleTab):
        super().__init__()
        self.tab = tab
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        self.btns = [button("+ 파티 만들기", "primary", self._add, "멤버들 접속·종료를 기준에 맞춰 함께 켜지게 해요"),
                     button("고치기", "", self._edit, "고른 파티를 고쳐요 (이미 시작한 일정은 고치기 전 그대로 둬요)"),
                     button("켜기 / 끄기", "", self._toggle, "꺼진 파티는 시간표에 적용되지 않아요"),
                     button("삭제", "danger", self._delete)]
        top = QHBoxLayout()
        for b in self.btns:
            top.addWidget(b)
        top.addStretch(1)
        self.admin_note = muted("파티를 만들고 고치는 것은 관리자만 할 수 있어요.")
        top.addWidget(self.admin_note)
        lay.addLayout(top)
        self.table = make_table(self.COLS)
        self.table.itemSelectionChanged.connect(self._show_preview)
        self.table.itemDoubleClicked.connect(lambda _i: self._edit())
        self.table.setMaximumHeight(px(260))
        lay.addWidget(self.table)
        self.prev_title = muted("파티를 고르면 날짜별로 함께 접속한 시간을 보여 줘요.")
        lay.addWidget(self.prev_title)
        self.prev = make_table(["날짜"])
        self.prev.setSelectionMode(QAbstractItemView.NoSelection)
        lay.addWidget(self.prev, 1)

    def parties(self) -> list[dict]:
        return list(((self.tab.data or {}).get("parties")) or [])

    def refresh(self) -> None:
        admin = self.tab.admin
        for b in self.btns:
            b.setVisible(admin)
        self.admin_note.setVisible(not admin)
        sel = self._selected_id()
        ps = self.parties()
        t = self.table
        t.blockSignals(True)
        t.setRowCount(len(ps))
        faint = T("faint")
        for i, P in enumerate(ps):
            active = P.get("on") is not False and len(P.get("members") or []) >= 2
            vals = ["켜짐" if P.get("on") is not False else "꺼짐", P.get("name") or "", party_member_text(P),
                    party_basis_text(P), party_period_text(P), party_off_text(P), f"{P.get('overlapH', '')}시간",
                    P.get("by") or ""]
            for c, v in enumerate(vals):
                it = item(v, color="" if active else faint, center=c == 0)
                it.setData(Qt.UserRole, P.get("id"))
                t.setItem(i, c, it)
            if P.get("id") == sel:
                t.selectRow(i)
        t.blockSignals(False)
        t.resizeColumnsToContents()
        self._show_preview()

    def _selected_id(self):
        r = self.table.currentRow()
        it = self.table.item(r, 0) if r >= 0 else None
        return it.data(Qt.UserRole) if it else None

    def _selected(self) -> dict | None:
        pid = self._selected_id()
        return next((P for P in self.parties() if P.get("id") == pid), None)

    def _show_preview(self) -> None:
        P = self._selected()
        S = self.tab.S
        if P is None or S is None:
            self.prev.setRowCount(0)
            self.prev_title.setText("파티를 고르면 날짜별로 함께 접속한 시간을 보여 줘요.")
            return
        fill_preview(self.prev, S, P, self.tab.pc_label)
        on = "" if (P.get("on") is not False) else " (꺼져 있어서 지금 시간표에는 적용 안 됨)"
        self.prev_title.setText(f"'{P.get('name')}' 날짜별 함께 접속{on} · 같은 seed면 언제 계산해도 같은 결과예요")

    # ----- 바꾸기 (관리자)
    def _save(self, lst: list[dict], note: str) -> None:
        self.tab.save_part("parties", lst, note)

    def _add(self) -> None:
        if self.tab.S is None:
            return
        dlg = PartyDialog(self.tab, None, self)
        if dlg.exec():
            N = dlg.result_party()
            self._save(self.parties() + [N], f"파티 만들기: {N['name']} ({party_member_text(N)})")

    def _edit(self) -> None:
        P = self._selected()
        if P is None or not self.tab.admin:
            return
        dlg = PartyDialog(self.tab, P, self)
        if not dlg.exec():
            return
        N = dlg.result_party()
        # 고치기 전에 이미 시작한 일정(지난 3주)은 고치기 전 그대로 (ptKeepSnapshot)
        snap = self.tab.S.keep_snapshot(P, N)
        N["keep"], N["keepAt"] = snap["keep"], snap["keepAt"]
        lst = [N if x.get("id") == P.get("id") else x for x in self.parties()]
        self._save(lst, f"파티 고치기: {N['name']}")

    def _toggle(self) -> None:
        P = self._selected()
        if P is None:
            return
        N = dict(P, on=(P.get("on") is False))
        lst = [N if x.get("id") == P.get("id") else x for x in self.parties()]
        self._save(lst, f"파티 {'켜기' if N['on'] else '끄기'}: {P.get('name')}")

    def _delete(self) -> None:
        P = self._selected()
        if P is None:
            return
        if QMessageBox.question(self, "파티 삭제", f"'{P.get('name')}' 파티를 지울까요?\n멤버들은 원래 시간표로 돌아가요.") \
                != QMessageBox.Yes:
            return
        self._save([x for x in self.parties() if x.get("id") != P.get("id")], f"파티 삭제: {P.get('name')}")


def fill_preview(table: QTableWidget, S: E.Schedule, P: dict, pc_label) -> None:
    """파티 하나 계산 결과: 날짜 · 기준 세션 · 멤버별 세션 · 함께 접속한 시간"""
    act = S.active_parties()
    act = [P if x.get("id") == P.get("id") else x for x in act]
    if not any(x is P for x in act):
        act = act + [P]
    C = S.pt_compute(P, S.others_for(P, act))
    fol = C["followers"]
    cols = ["날짜", "기준" if P.get("basis") == "leader" else "랜덤 기준"] + fol + ["함께 접속"]
    table.setColumnCount(len(cols))
    table.setHorizontalHeaderLabels(cols)
    table.setRowCount(len(C["stats"]))

    def span(s, e, d):
        return (("전일 " if E.fmt_date(s) < d else "") + hm_of(s) + " ~ "
                + ("익일 " if E.fmt_date(e) > E.fmt_date(s) else "") + hm_of(e))
    need = float(P.get("overlapH") or 0) * H
    for i, st in enumerate(C["stats"]):
        b = st["base"]
        d = st["d"]
        table.setItem(i, 0, item(d))
        table.setItem(i, 1, item(span(b["s"], b["e"], d)))
        for j, k in enumerate(fol):
            x = next((q for q in C["out"][k] if q["base"] is b), None)
            table.setItem(i, 2 + j, item(span(x["s"], x["e"], d) if x else "(없음)"))
        tg = st["together"]
        table.setItem(i, 2 + len(fol), item(dur_text(tg), color=T("danger") if tg < need else T("success"), bold=True))
    table.resizeColumnsToContents()


class PartyDialog(QDialog):
    """파티 만들기·고치기"""

    def __init__(self, tab: ScheduleTab, P: dict | None, parent=None):
        super().__init__(parent)
        self.tab = tab
        self.P = P
        self.setWindowTitle("파티 고치기" if P else "파티 만들기")
        self.resize(px(860), px(720))
        P = P or {}
        S = tab.S
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.name = QLineEdit(P.get("name") or "")
        self.name.setPlaceholderText("예: 23/24용프")
        form.addRow("이름", self.name)
        # 멤버: 사용 중인 번호·군 (이미 들어 있는 멤버는 그대로 보임)
        self.members: dict[str, QCheckBox] = {}
        mw = QWidget()
        mrow = FlowLayout(mw, spacing=4)
        had = set(P.get("members") or [])
        for a in tab.numbers():
            for g in ("A", "B"):
                k = f"{a}{g}"
                if not S.is_used(a, g) and k not in had:
                    continue
                cb = QCheckBox(k)
                cb.setChecked(k in had)
                cb.setToolTip(tab.pc_label(a) + f" {g}군")
                cb.toggled.connect(self._members_changed)
                self.members[k] = cb
                mrow.addWidget(cb)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(mw)
        scroll.setMaximumHeight(px(110))
        scroll.setFrameShape(QFrame.NoFrame)
        form.addRow("멤버", scroll)
        self.basis = QComboBox()
        self.basis.addItems(["기준 계정 시간에 맞춤", "파티용 새 랜덤 시간표"])
        self.basis.setCurrentIndex(0 if P.get("basis", "leader") == "leader" else 1)
        self.leader = QComboBox()
        self.basis.currentIndexChanged.connect(self._members_changed)
        form.addRow("기준", group(self.basis, self.leader))
        self.frm = date_edit(str_qdate(P["from"]) if P.get("from") else kst_qdate())
        self.until = date_edit(str_qdate(P["until"]) if P.get("until") else kst_qdate(30))
        self.no_until = QCheckBox("해제할 때까지 (끝일 없음)")
        self.no_until.setChecked(not P.get("until"))
        self.no_until.toggled.connect(lambda on: self.until.setEnabled(not on))
        self.until.setEnabled(not self.no_until.isChecked())
        form.addRow("기간", group(self.frm, "~", self.until, self.no_until))
        self.off_min = spin(1, 600, int(P.get("offMin", 15)), "분")
        self.off_max = spin(1, 600, int(P.get("offMax", 60)), "분")
        form.addRow("어긋남", group(self.off_min, "~", self.off_max,
                                   "접속·종료를 이만큼 어긋나게 (같이 누른 것처럼 안 보이게)"))
        self.overlap = spin(0, 24, float(P.get("overlapH", 8)), "시간", dec=1)
        form.addRow("함께 접속", group(self.overlap, "이상 함께 켜져 있게"))
        self.seed = int(P.get("seed") or random.randint(1, 999999999))
        self.seed_lab = muted()
        form.addRow("난수 씨앗", group(self.seed_lab, button("🎲 다시 뽑기", "", self._reseed,
                                                         "어긋남 위치를 새로 뽑아요 (결과가 바뀌어요)")))
        lay.addLayout(form)
        self.prev_note = muted()
        lay.addWidget(self.prev_note)
        self.prev = make_table(["날짜"])
        self.prev.setSelectionMode(QAbstractItemView.NoSelection)
        lay.addWidget(self.prev, 1)
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Save).setText("저장")
        bb.button(QDialogButtonBox.Cancel).setText("취소")
        bb.accepted.connect(self._accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self._leader_want = P.get("leader") or ""
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self._preview)
        for w in (self.frm, self.until):
            w.dateChanged.connect(self._timer.start)
        for w in (self.off_min, self.off_max, self.overlap):
            w.valueChanged.connect(self._timer.start)
        self.no_until.toggled.connect(self._timer.start)
        self.leader.currentIndexChanged.connect(self._timer.start)
        self._members_changed()
        self._show_seed()

    def _chosen(self) -> list[str]:
        return [k for k, cb in self.members.items() if cb.isChecked()]

    def _members_changed(self) -> None:
        cur = self.leader.currentText() or self._leader_want
        self.leader.blockSignals(True)
        self.leader.clear()
        ms = self._chosen()
        self.leader.addItems(ms)
        if cur in ms:
            self.leader.setCurrentText(cur)
        self.leader.blockSignals(False)
        self.leader.setEnabled(self.basis.currentIndex() == 0)
        self._timer.start()

    def _reseed(self) -> None:
        self.seed = random.randint(1, 999999999)
        self._show_seed()
        self._timer.start()

    def _show_seed(self) -> None:
        self.seed_lab.setText(str(self.seed))

    def result_party(self) -> dict:
        P = dict(self.P or {})
        for k in ("keep", "keepAt"):
            P.pop(k, None)
        P.update({
            "name": self.name.text().strip(), "members": self._chosen(),
            "basis": "leader" if self.basis.currentIndex() == 0 else "random",
            "leader": self.leader.currentText() if self.basis.currentIndex() == 0 else "",
            "from": qdate_str(self.frm.date()), "until": "" if self.no_until.isChecked() else qdate_str(self.until.date()),
            "offMin": self.off_min.value(), "offMax": max(self.off_min.value(), self.off_max.value()),
            "overlapH": round(self.overlap.value(), 1), "seed": self.seed,
        })
        P.setdefault("on", True)
        if not P.get("id"):
            P["id"] = secrets.token_hex(4)
            P["by"] = self.tab.repo.actor or ""
            P["created_at"] = E.kst_now().strftime("%Y-%m-%dT%H:%M:%S")
        return P

    def _preview(self) -> None:
        P = self.result_party()
        if len(P["members"]) < 2 or (P["basis"] == "leader" and not P["leader"]):
            self.prev.setRowCount(0)
            self.prev_note.setText("멤버를 2명 이상 고르면 미리보기가 나와요.")
            return
        S = self.tab.S
        # 고치는 중인 파티는 빼고 다른 켜진 파티와 같이 계산
        others = [x for x in S.active_parties() if x.get("id") != P.get("id")]
        tmp = E.Schedule(S.DATA, S.USE, others + [P], S.ST, S.SEED)
        fill_preview(self.prev, tmp, P, self.tab.pc_label)
        self.prev_note.setText("미리보기: 날짜별 기준 세션, 멤버 세션, 함께 접속한 시간 (빨간색 = 함께 접속 최소 시간보다 짧음)")

    def _accept(self) -> None:
        P = self.result_party()
        if not P["name"]:
            QMessageBox.warning(self, "파티", "이름을 넣어 주세요.")
            return
        if len(P["members"]) < 2:
            QMessageBox.warning(self, "파티", "멤버를 2명 이상 골라 주세요.")
            return
        if P["basis"] == "leader" and P["leader"] not in P["members"]:
            QMessageBox.warning(self, "파티", "기준 계정을 골라 주세요.")
            return
        if P["until"] and P["until"] < P["from"]:
            QMessageBox.warning(self, "파티", "끝일이 시작일보다 앞이에요.")
            return
        taken = {}
        for x in self.tab.S.active_parties():
            if x.get("id") != P.get("id"):
                for k in x["members"]:
                    taken[k] = x.get("name")
        dup = [f"{k}({taken[k]})" for k in P["members"] if k in taken]
        if dup and QMessageBox.question(self, "파티", "다른 켜진 파티에도 들어 있는 멤버가 있어요: " + ", ".join(dup)
                                        + "\n그래도 저장할까요?") != QMessageBox.Yes:
            return
        self.accept()


# ================================================================ 시간표 짜기
class GenView(QScrollArea):
    def __init__(self, tab: ScheduleTab):
        super().__init__()
        self.tab = tab
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        body = QWidget()
        self.setWidget(body)
        lay = QVBoxLayout(body)
        lay.setContentsMargins(0, 0, px(6), 0)
        lay.setSpacing(12)
        self.admin_note = QLabel("시간표 짜기와 기준·사용 체크 바꾸기는 관리자만 할 수 있어요. (보기만 돼요)")
        self.admin_note.setObjectName("hintBox")
        lay.addWidget(self.admin_note)

        # ----- 기준
        self.op_min = spin(1, 24, 10, "시간", dec=1)
        self.op_max = spin(1, 24, 12, "시간", dec=1)
        self.rest_on = QCheckBox("캐릭터 휴식")
        self.rest_min = spin(0, 72, 12, "시간", dec=1)
        self.rest_max = spin(0, 72, 14, "시간", dec=1)
        self.sw_on = QCheckBox("PC 교대 간격")
        self.sw_min = spin(0, 600, 15, "분")
        self.sw_max = spin(0, 600, 60, "분")
        self.sp_min = spin(1, 120, 20, "분")
        self.rest_warn = QLabel(REST_WARN)
        self.rest_warn.setWordWrap(True)
        self.rest_on.toggled.connect(self._rest_warn)
        # 짜는 방식 (v7.2~7.4)
        self.trait_on = QCheckBox("번호마다 성향")
        self.btn_reseed = button("🎲 성향 새로 뽑기", "", self._reseed,
                                 "번호마다 성향만 새로 정해요 (시간표는 [실행]을 눌러야 바뀌어요)")
        self.btn_traits = button("번호별 성향 보기 ▾", "", self._toggle_traits)
        self.btn_traits.setCheckable(True)
        self.ov_on = QCheckBox("겹침 남기기")
        self.ov_pct = spin(1, 30, 8, "%")
        self.ir_on = QCheckBox("가끔 변칙")
        self.ir_pct = spin(1, 30, 10, "%")
        self.traits_box = QLabel()
        self.traits_box.setTextFormat(Qt.RichText)
        self.traits_box.setWordWrap(True)
        self.traits_box.setVisible(False)
        self.btn_set = button("기준 저장", "primary", self._save_settings)
        grid = QGridLayout()
        grid.setHorizontalSpacing(px(8))
        grid.addWidget(QLabel("가동 시간"), 0, 0)
        grid.addWidget(group(self.op_min, "~", self.op_max, "한 번 켜서 끌 때까지"), 0, 1)
        grid.addWidget(self.rest_on, 1, 0)
        grid.addWidget(group(self.rest_min, "~", self.rest_max, "같은 캐릭터 종료 → 다음 접속"), 1, 1)
        grid.addWidget(self.sw_on, 2, 0)
        grid.addWidget(group(self.sw_min, "~", self.sw_max, "같은 PC A 종료 → B 접속 (A·B 번갈아 쓰는 번호만)"), 2, 1)
        grid.addWidget(QLabel("최소 간격"), 3, 0)
        grid.addWidget(group(self.sp_min, "서로 다른 계정의 접속·종료 시각을 이만큼 떨어뜨림 (파티 계산 · 이어서 뽑기)"), 3, 1)
        grid.addWidget(self.rest_warn, 4, 0, 1, 2)
        grid.addWidget(QLabel("<b>짜는 방식</b>"), 5, 0, 1, 2)
        grid.addWidget(self.trait_on, 6, 0)
        grid.addWidget(group(self.btn_reseed, self.btn_traits,
                             "번호마다 가동 시간·휴식 습관·변칙 비율을 다르게 (30일을 펼쳐도 번호끼리 공통점이 안 잡히게)"), 6, 1)
        grid.addWidget(self.ov_on, 7, 0)
        grid.addWidget(group(self.ov_pct, "접속·종료 일부를 같은 팀 다른 번호 바로 옆에 일부러 붙여 둠 (자로 잰 모양 피하기)"), 7, 1)
        grid.addWidget(self.ir_on, 8, 0)
        grid.addWidget(group(self.ir_pct, "세션 일부를 짧게만 켜기 · 하루 쉬기 · 나눠 켜기로 (매일 같은 리듬 깨기, 번호마다 비율 다름)"), 8, 1)
        gw = QWidget()
        gl = QVBoxLayout(gw)
        gl.setContentsMargins(0, 0, 0, 0)
        gl.addLayout(grid)
        gl.addWidget(self.traits_box)
        gl.addWidget(self.btn_set, 0, Qt.AlignLeft)
        lay.addWidget(block("가동·휴식 기준", gw, icon="", tip="시간표 짜기와 파티 계산에 써요"))

        # ----- 사용 체크
        self.use_box = QWidget()
        self.use_row = FlowLayout(self.use_box, spacing=6)
        self.use_checks: dict[tuple[int, str], QCheckBox] = {}
        self.btn_use = button("사용 체크 저장", "primary", self._save_use)
        uw = QWidget()
        ul = QVBoxLayout(uw)
        ul.setContentsMargins(0, 0, 0, 0)
        ul.addWidget(muted("체크를 끈 번호·군은 오늘 일정, 파티 계산, 시간표 짜기에서 모두 빠져요 (지금 세션은 지우지 않고 그대로 둬요)."))
        ul.addWidget(self.use_box)
        ul.addWidget(self.btn_use, 0, Qt.AlignLeft)
        lay.addWidget(block("사용 체크", uw))

        # ----- 실행
        self.mode_cont = QRadioButton("② 이어서 새로 뽑기 (평소에 쓰는 것)")
        self.mode_fresh = QRadioButton("① 처음부터 새로 짜기")
        self.mode_cont.setChecked(True)
        self.when = QComboBox()
        self.when.addItems(["지금 켜진 세션 + 이미 잡힌 다음 접속 하나까지 그대로", "지금 켜진 세션까지 그대로",
                            "정한 날짜·시각 전에 시작한 세션까지 그대로"])
        self.cut = QDateTimeEdit(QDateTime(kst_qdate(1), QTime(0, 0)))
        self.cut.setCalendarPopup(True)
        self.cut.setDisplayFormat("yyyy-MM-dd HH:mm")
        wheel_only_when_focused(self.cut)
        self.when.currentIndexChanged.connect(lambda i: self.cut.setEnabled(i == 2))
        self.cut.setEnabled(False)
        self.days = spin(1, 62, 30, "일")
        self.f_start = date_edit(kst_qdate(1))
        self.f_days = spin(1, 62, 30, "일")
        self.f_b = QCheckBox("B군 포함 (A·B 둘 다 쓰는 번호는 번갈아)")
        self.f_b.setChecked(False)
        self.f_last = spin(1, 200, 38)
        self._def_sig = None
        self.cont_box = group("언제부터", self.when, self.cut, "새로 짤 기간", self.days)
        self.fresh_box = group("시작일", self.f_start, "기간", self.f_days, "번호 1 ~", self.f_last, self.f_b)
        self.mode_cont.toggled.connect(self._mode_changed)
        self.btn_run = button("실행", "primary", self._run)
        self.result = QLabel("")
        self.result.setObjectName("hintBox")
        self.result.setWordWrap(True)
        self.result.setTextFormat(Qt.RichText)
        self.result.setVisible(False)
        rw = QWidget()
        rl = QVBoxLayout(rw)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(8)
        rl.addWidget(group(self.mode_cont, self.mode_fresh))
        rl.addWidget(self.cont_box)
        rl.addWidget(self.fresh_box)
        self.mode_hint = muted()
        self.mode_hint.setWordWrap(True)
        rl.addWidget(self.mode_hint)
        rl.addWidget(self.btn_run, 0, Qt.AlignLeft)
        rl.addWidget(self.result)
        lay.addWidget(block("시간표 짜기", rw, main=True))
        self._mode_changed()

        # ----- 최근 기록 · 되돌리기
        self.runs = QListWidget()
        self.runs.setMinimumHeight(px(160))
        self.runs.setWordWrap(True)
        self.btn_undo = button("되돌리기", "", self._undo, "가장 최근 시간표 짜기 전으로 돌려놔요 (최근 3번까지)")
        hw = QWidget()
        hl = QVBoxLayout(hw)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.addWidget(self.runs)
        hl.addWidget(self.btn_undo, 0, Qt.AlignLeft)
        lay.addWidget(block("최근 실행 기록", hw))
        lay.addStretch(1)
        self._busy = False

    def _mode_changed(self) -> None:
        cont = self.mode_cont.isChecked()
        self.cont_box.setVisible(cont)
        self.fresh_box.setVisible(not cont)
        self.mode_hint.setText(
            "남길 세션 뒤는 지우고, 마지막 남긴 종료부터 기간 끝까지 새로 짜요. 사용 중인 군이 있는 번호만, "
            "A·B 둘 다 쓰면 번갈아, 한 군만 쓰면 그 군만. 미사용 번호·군은 건드리지 않아요." if cont else
            "사용 중인 번호·군의 지금 시간표를 모두 버리고 시작일부터 새로 짜요 (미사용 번호·군은 그대로 둬요). "
            "실행 전에 한 번 더 물어봐요.")

    # ----- 그리기
    def refresh(self) -> None:
        tab = self.tab
        S = tab.S
        d = tab.data or {}
        admin = tab.admin
        self.admin_note.setVisible(not admin)
        st = E.abs_settings(d.get("settings") or {})
        self.op_min.setValue(float(st["opMin"]))
        self.op_max.setValue(float(st["opMax"]))
        self.rest_on.setChecked(bool(st.get("restOn")))
        self.rest_min.setValue(float(st.get("restMin", 6)))
        self.rest_max.setValue(float(st.get("restMax", 24)))
        self.sw_on.setChecked(bool(st.get("swOn")))
        self.sw_min.setValue(int(float(st.get("swMin", 15))))
        self.sw_max.setValue(int(float(st.get("swMax", 60))))
        self.sp_min.setValue(int(float(st.get("spMin", 4))))
        self.trait_on.setChecked(bool(st.get("traitOn")))
        self.ov_on.setChecked(bool(st.get("ovOn")))
        self.ov_pct.setValue(int(float(st.get("ovPct", 8))))
        self.ir_on.setChecked(bool(st.get("irOn")))
        self.ir_pct.setValue(int(float(st.get("irPct", 10))))
        self._rest_warn()
        self._fill_traits()
        # 사용 체크
        while self.use_row.count():
            w = self.use_row.takeAt(0).widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        self.use_checks.clear()
        nums = tab.numbers()
        for a in nums:
            box = QWidget()
            h = QHBoxLayout(box)
            h.setContentsMargins(px(6), px(2), px(6), px(2))
            h.setSpacing(px(4))
            lab = QLabel(str(a))
            lab.setToolTip(tab.pc_label(a))
            lab.setMinimumWidth(px(22))
            h.addWidget(lab)
            for g in ("A", "B"):
                cb = QCheckBox(g)
                cb.setChecked(S.is_used(a, g) if S else True)
                cb.setEnabled(admin)
                self.use_checks[(a, g)] = cb
                h.addWidget(cb)
            box.setObjectName("cardSlot")
            self.use_row.addWidget(box)
        # ① 처음부터 짜기 기본값: 번호 = 이 팀 가장 큰 번호, B군 포함 = 이 팀에 B군 사용 번호가 있을 때만 (v7.7 보완)
        dsig = (tuple(nums), repr(sorted(((d.get("use_check") or {}).items()), key=lambda x: str(x[0]))))
        if dsig != self._def_sig:
            self._def_sig = dsig
            if nums:
                self.f_last.setValue(max(nums))
            self.f_b.setChecked(bool(S) and any(S.is_used(a, "B") for a in nums))
        for w in (self.op_min, self.op_max, self.rest_on, self.rest_min, self.rest_max, self.sw_on, self.sw_min,
                  self.sw_max, self.sp_min, self.trait_on, self.btn_reseed, self.ov_on, self.ov_pct, self.ir_on, self.ir_pct,
                  self.btn_set, self.btn_use, self.btn_run, self.btn_undo,
                  self.mode_cont, self.mode_fresh, self.when, self.days, self.f_start, self.f_days, self.f_b, self.f_last):
            w.setEnabled(admin and not self._busy)
        self.cut.setEnabled(admin and self.when.currentIndex() == 2)
        # 기록
        self.runs.clear()
        for r in d.get("runs") or []:
            self.runs.addItem(QListWidgetItem(f"{r.get('at', '')} · {r.get('by', '')} · {r.get('note', '')}"))
        if not (d.get("runs") or []):
            self.runs.addItem("아직 실행 기록이 없어요.")
        nb = len(d.get("backups") or [])
        self.btn_undo.setText(f"되돌리기 (백업 {nb}개)")
        self.btn_undo.setEnabled(admin and nb > 0 and not self._busy)

    # ----- 저장
    def _settings_value(self) -> dict:
        cur = dict((self.tab.data or {}).get("settings") or {})
        cur.update({"opMin": round(self.op_min.value(), 1), "opMax": round(max(self.op_min.value(), self.op_max.value()), 1),
                    "restOn": 1 if self.rest_on.isChecked() else 0, "restMin": round(self.rest_min.value(), 1),
                    "restMax": round(max(self.rest_min.value(), self.rest_max.value()), 1),
                    "swOn": 1 if self.sw_on.isChecked() else 0, "swMin": self.sw_min.value(),
                    "swMax": max(self.sw_min.value(), self.sw_max.value()), "spMin": self.sp_min.value(),
                    "traitOn": 1 if self.trait_on.isChecked() else 0, "traitSeed": int(cur.get("traitSeed") or 1),
                    "ovOn": 1 if self.ov_on.isChecked() else 0, "ovPct": self.ov_pct.value(),
                    "irOn": 1 if self.ir_on.isChecked() else 0, "irPct": self.ir_pct.value()})
        return cur

    def _rest_warn(self) -> None:
        self.rest_warn.setStyleSheet(f"color:{T('warn')}; font-weight:bold;")
        self.rest_warn.setVisible(self.rest_on.isChecked())

    def _toggle_traits(self) -> None:
        on = self.btn_traits.isChecked()
        self.btn_traits.setText("번호별 성향 보기 ▴" if on else "번호별 성향 보기 ▾")
        self.traits_box.setVisible(on)
        self._fill_traits()

    def _fill_traits(self) -> None:
        """번호별 성향 보기 (저장된 기준으로): 번호 · 가동 평균 · 휴식 · 변칙 %"""
        if not self.btn_traits.isChecked():
            return
        d = self.tab.data or {}
        st = E.abs_settings(d.get("settings") or {})
        if not st.get("traitOn"):
            self.traits_box.setText(f"<span style='color:{T('muted')}'>[번호마다 성향]이 꺼져 있어요. 켜고 [기준 저장]을 누르면 보여요.</span>")
            return
        rows = E.traits_preview(team_tid(self.tab.repo), d.get("sched") or {}, d.get("use_check") or {}, d.get("settings") or {})
        rest_word = "휴식" if not st.get("restOn") else "쉬는 간격"
        cells = []
        for x in rows:
            t = f"<b>{int(x['a']):02d}번</b> 가동 {x['len']}h {x['lenW']}"
            if x["gap"] is not None:
                t += f" · {rest_word} {x['gap']}h {x['gapW']}"
            if x["ir"] is not None:
                t += f" · 변칙 {x['ir']}%"
            cells.append(t)
        per_row = 2
        trs = "".join("<tr>" + "".join(f"<td style='padding:1px 28px 1px 0; white-space:nowrap'>{c}</td>" for c in cells[i:i + per_row]) + "</tr>"
                      for i in range(0, len(cells), per_row))
        self.traits_box.setText(f"<span style='color:{T('muted')}'>성향 뽑기 번호 {st.get('traitSeed', 1)} · "
                                f"가동·휴식 = 평균(시간), 짧은 편/보통/긴 편</span><table>{trs}</table>")

    def _reseed(self) -> None:
        cur = dict((self.tab.data or {}).get("settings") or {})
        seed = int(cur.get("traitSeed") or 1) + 1
        if QMessageBox.question(self, "성향 새로 뽑기", "번호마다 성향을 새로 뽑을까요?\n"
                                "(성향만 바뀌고, 시간표는 [실행]을 눌러야 바뀌어요)") != QMessageBox.Yes:
            return
        cur["traitSeed"] = seed
        self.tab.save_part("settings", cur, f"성향 새로 뽑기 (번호 {seed})")

    def _save_settings(self) -> None:
        v = self._settings_value()
        note = (f"가동 {v['opMin']}~{v['opMax']}시간, 휴식 {'켬' if v['restOn'] else '끔'} {v['restMin']}~{v['restMax']}시간, "
                f"교대 {'켬' if v['swOn'] else '끔'} {v['swMin']}~{v['swMax']}분, 최소 간격 {v['spMin']}분, "
                f"성향 {'켬' if v['traitOn'] else '끔'}, 겹침 {str(v['ovPct']) + '%' if v['ovOn'] else '끔'}, "
                f"변칙 {str(v['irPct']) + '%' if v['irOn'] else '끔'}")
        self.tab.save_part("settings", v, note)

    def _save_use(self) -> None:
        cur = copy.deepcopy((self.tab.data or {}).get("use_check") or {})
        off = []
        for (a, g), cb in self.use_checks.items():
            cur.setdefault(str(a), {})
            cur[str(a)][g + "_use"] = "사용" if cb.isChecked() else "미사용"
            if not cb.isChecked():
                off.append(f"{a}{g}")
        self.tab.save_part("use_check", cur, "미사용: " + (", ".join(off) or "없음"))

    # ----- 실행
    def _run(self) -> None:
        tab = self.tab
        if tab.S is None or self._busy:
            return
        d = tab.data or {}
        sched = copy.deepcopy(d.get("sched") or {})
        use = d.get("use_check") or {}
        settings = self._settings_value()
        stored = E.abs_settings(d.get("settings") or {})
        if any(float(settings[k]) != float(stored.get(k, -1)) for k in SETTING_KEYS):
            if QMessageBox.question(self, "시간표 짜기", "기준을 바꾸고 아직 [기준 저장]을 안 눌렀어요.\n"
                                    "화면에 있는 기준으로 짤까요? (기준도 같이 저장돼요)") != QMessageBox.Yes:
                return
            save_settings = settings
        else:
            save_settings = None
        actor = tab.repo.actor or ""
        tid = team_tid(tab.repo)
        at = E.kst_now().strftime("%Y-%m-%d %H:%M")
        if self.mode_cont.isChecked():
            mode = ["next", "now", "at"][self.when.currentIndex()]
            cut = None
            if mode == "at":
                q = self.cut.dateTime()
                cut = datetime(q.date().year(), q.date().month(), q.date().day(), q.time().hour(), q.time().minute())
            days = self.days.value()
            if QMessageBox.question(self, "이어서 새로 뽑기",
                                    f"{self.when.currentText()}, 그 뒤 {days}일을 새로 짤까요?\n"
                                    "실행 전 시간표는 백업해 두고 [되돌리기]로 돌릴 수 있어요.") != QMessageBox.Yes:
                return

            def work():
                _before, st = E.regen_continue(sched, use, settings, mode, cut, days, tid=tid)
                note = (f"이어서 새로 뽑기 ({mode}, {days}일): {st['numbers']}대, 남김 {st['kept']}, 새 세션 {st['made']}, "
                        f"가동 {st['minH']}~{st['maxH']}시간 (평균 {st['avgH']}), 휴식 기준 못 맞춤 {st['restMiss']}, "
                        f"{st['floor']} ~ {st['until']}" + run_extra(st))
                if save_settings is not None:
                    tab.repo.set_schedule_part("settings", save_settings, "시간표 짜기 전에 기준 저장")
                tab.repo.save_schedule(sched, note, {"kind": "continue", "at": at, "by": actor, "note": note, "stats": st})
                return note
        else:
            start, days, with_b, last = qdate_str(self.f_start.date()), self.f_days.value(), self.f_b.isChecked(), self.f_last.value()
            box = QMessageBox(QMessageBox.Warning, "처음부터 새로 짜기",
                              f"번호 1~{last}의 사용 중인 번호·군 시간표를 모두 버리고 {start}부터 {days}일을 새로 짤까요?\n"
                              "(미사용 번호·군은 그대로 둬요. 실행 전 시간표는 백업해 두고 [되돌리기]로 돌릴 수 있어요.)",
                              QMessageBox.Yes | QMessageBox.No, self)
            box.button(QMessageBox.Yes).setText("통째로 새로 짜기")
            box.button(QMessageBox.No).setText("취소")
            box.setDefaultButton(QMessageBox.No)
            if box.exec() != QMessageBox.Yes:
                return

            def work():
                new, st = E.generate_fresh(sched, use, settings, start, days, with_b, last, tid=tid)
                note = (f"처음부터 새로 짜기 ({start}부터 {days}일, {'B군 포함' if with_b else 'A군만'}): {st['numbers']}대, "
                        f"새 세션 {st['made']}, 가동 {st['minH']}~{st['maxH']}시간 (평균 {st['avgH']}), "
                        f"휴식 기준 못 맞춤 {st['restMiss']}" + run_extra(st))
                if save_settings is not None:
                    tab.repo.set_schedule_part("settings", save_settings, "시간표 짜기 전에 기준 저장")
                tab.repo.save_schedule(new, note, {"kind": "fresh", "at": at, "by": actor, "note": note, "stats": st})
                return note
        self._set_busy(True)

        def done(note) -> None:
            self._set_busy(False)
            self.result.setText("<b>끝났어요.</b> " + note)
            self.result.setVisible(True)
            tab.changed.emit()
            reload_async(tab)

        def fail(e) -> None:
            self._set_busy(False)
            if not isinstance(e, RepoError):
                logsetup.log.exception("시간표 짜기 실패", exc_info=e)
            QMessageBox.warning(self, "시간표 짜기", f"저장하지 못했어요: {e}")
        bg().run(tab.repo, work, done, fail)

    def _set_busy(self, on: bool) -> None:
        self._busy = on
        self.btn_run.setText("짜는 중..." if on else "실행")
        self.btn_run.setEnabled(not on)
        self.btn_undo.setEnabled(not on and bool((self.tab.data or {}).get("backups")))

    def _undo(self) -> None:
        backs = (self.tab.data or {}).get("backups") or []
        if not backs:
            return
        b = backs[0]
        if QMessageBox.question(self, "되돌리기", f"이 실행 전으로 시간표를 돌려놓을까요?\n\n{b.get('note', '')}") \
                != QMessageBox.Yes:
            return
        tab = self.tab

        def done(_n) -> None:
            self.result.setText("<b>되돌렸어요.</b> " + str(b.get("note", "")))
            self.result.setVisible(True)
            tab.changed.emit()
            reload_async(tab)

        def fail(e) -> None:
            QMessageBox.warning(self, "되돌리기", str(e))
        bg().run(tab.repo, tab.repo.undo_schedule, done, fail)
