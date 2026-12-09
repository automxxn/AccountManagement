"""시간표 · PC 조종 현황판 오른쪽 '처리할 일' (기존 관제탑의 처리할 일 · 지연을 옮김).

붙는 화면(tab)이 줄 것: repo, S(시간표), task_pcs(), task_accs(), checks_changed(), isVisible().

- 위: 처리 지연 = 지난 6시간 안의 접속·종료 중 아직 [처리] 안 한 것 (없으면 '밀린 일 없음')
- 아래: 다음 일정 · 24시간 (처음엔 12개, 더 보기로 전부)
- [처리]를 누르면 팀 모두에게 처리됨으로 보이고(서버에 기록), 그 줄은 어둡게. '처리한 것도 보기'를 켜야 다시 보임.
- 처리 체크 키는 기존 관제탑과 같다 (schedlines.check_key).
"""
from __future__ import annotations

import html

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox, QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QMessageBox, QPushButton, QScrollArea,
    QSizePolicy, QVBoxLayout, QWidget,
)

from .. import logsetup
from .. import schedule as E
from ..db import RepoError
from . import sheet as _sheet
from .bg import bg
from .common import T, button, px
from .pcboard import slot_view
from .schedlines import DAY_AHEAD, LATE_WINDOW, all_events, check_info, diff_tag

SOON_MIN = 10        # 이 분 안에 다가온 일정은 강조
FIRST_N = 12         # 다음 일정 처음 보이는 개수


def _hm(ms: int) -> str:
    return E.local_dt(ms).strftime("%H:%M")


def _dur(ms: float) -> str:
    m = max(0, int(round(ms / E.PT_M)))
    h, mm = divmod(m, 60)
    if h and mm:
        return f"{h}시간 {mm}분"
    return f"{h}시간" if h else f"{mm}분"


def _span(text: str, key: str, bold: bool = False) -> str:
    return f"<span style='color:{T(key)};{'font-weight:bold;' if bold else ''}'>{text}</span>"


class TaskPanel(QFrame):
    def __init__(self, tab):
        super().__init__()
        self.tab = tab
        self.repo = tab.repo
        self.setObjectName("taskPanel")
        self.checks: dict = {}
        self.show_all = False
        self._sig = None
        self._polling = False
        v = QVBoxLayout(self)
        v.setContentsMargins(px(12), px(10), px(6), px(8))
        v.setSpacing(px(6))
        head = QHBoxLayout()
        title = QLabel("처리할 일")
        title.setObjectName("taskTitle")
        head.addWidget(title)
        head.addStretch(1)
        self.show_done = QCheckBox("처리한 것도 보기")
        self.show_done.setChecked(_sheet.settings().value("task_show_done", "0") == "1")
        self.show_done.toggled.connect(self._done_toggled)
        head.addWidget(self.show_done)
        head.addSpacing(px(6))
        v.addLayout(head)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        v.addWidget(self.scroll, 1)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(20000)          # 20초마다: 남은 시간 + 다른 사람이 처리한 것

    # ----- 데이터
    def set_checks(self, checks: dict | None) -> None:
        changed = checks is not None and checks != self.checks
        if checks is not None:
            self.checks = dict(checks)
        self.refresh()
        if changed:
            self.tab.checks_changed()    # 다른 사람이 처리한 것 → 현황판 지연 표시도

    def _tick(self) -> None:
        if not self.tab.isVisible() or self._polling:   # 칸을 숨겨도 현황판 지연 표시에 씀
            return
        self._polling = True

        def ok(c) -> None:
            self._polling = False
            self.set_checks(c)

        def fail(e) -> None:
            self._polling = False
            logsetup.log.warning("처리 체크 읽기 실패: %s", e)
            self.refresh()
        bg().run(self.repo, self.repo.load_schedule_checks, ok, fail)

    def _done_toggled(self, on: bool) -> None:
        _sheet.settings().setValue("task_show_done", "1" if on else "0")
        self.refresh()

    def _nick(self, acct: int, grp: str) -> str:
        pc = next((p for p in self.tab.task_pcs() if p.no == acct), None)
        if pc is None:
            return ""
        slot = 1 if grp == "A" else 2
        _aid, acc, _game, ch = slot_view(pc, slot, self.tab.task_accs())
        return ch.nickname if ch else ""

    def _press(self, ev: dict, done_now: bool) -> None:
        """[처리] / [처리됨](취소). 화면은 바로 바꾸고 서버에는 뒤에서."""
        key, tm = ev["key"], E.abs_local(ev["time"])
        if done_now:
            self.checks.pop(key, None)
        else:
            now = E.local_dt(E.kst_now_ms()).strftime("%Y-%m-%dT%H:%M:%S")
            self.checks[key] = {"by": self.repo.me.display_name, "at": now, "tm": tm}
        self.refresh()
        self.tab.checks_changed()     # 현황판 카드의 지연 표시도 바로

        def fail(e) -> None:
            QMessageBox.warning(self, "처리 안 됨", str(e))
            self._tick()
        bg().run(self.repo, lambda: self.repo.set_schedule_check(key, not done_now, tm), None, fail)

    # ----- 그리기
    def refresh(self) -> None:
        S = self.tab.S
        if S is None:
            return
        now = E.kst_now_ms()
        show_done = self.show_done.isChecked()
        ev = all_events(S, now)
        chk = self.checks
        late = [e for e in ev if e["time"] < now and now - e["time"] <= LATE_WINDOW
                and (show_done or not check_info(chk, e))]
        up_all = [e for e in ev if now <= e["time"] <= now + DAY_AHEAD and (show_done or not check_info(chk, e))]
        up = up_all if self.show_all else up_all[:FIRST_N]
        n_late = sum(1 for e in late if not check_info(chk, e))
        sig = (now // E.PT_M, show_done, self.show_all, tuple((e["key"], bool(check_info(chk, e))) for e in late + up),
               len(up_all), T("ink"))
        if sig == self._sig:
            return
        self._sig = sig
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(0, 0, px(6), 0)
        lay.setSpacing(px(2))
        if late:
            lay.addWidget(self._head(f"● 처리 지연 {n_late}", "warn"))
            for e in late:
                lay.addWidget(self._row(e, now))
        else:
            lay.addWidget(self._head("● 밀린 일 없음", "success"))
        line = QFrame()
        line.setObjectName("cardLine")
        line.setFixedHeight(1)
        lay.addSpacing(px(4))
        lay.addWidget(line)
        lay.addWidget(self._head("다음 일정 · 24시간", "muted"))
        for e in up:
            lay.addWidget(self._row(e, now))
        if not up_all:
            lay.addWidget(self._head("예정 없음", "faint"))
        if len(up_all) > FIRST_N:
            text = "▲ 12개만 보기" if self.show_all else f"▼ 나머지 {len(up_all) - FIRST_N}개 더 보기 (24시간 안 전부 {len(up_all)}개)"
            lay.addWidget(button(text, "", self._toggle_all))
        lay.addStretch(1)
        pos = self.scroll.verticalScrollBar().value()
        self.scroll.setWidget(body)
        self.scroll.verticalScrollBar().setValue(pos)

    def _toggle_all(self) -> None:
        self.show_all = not self.show_all
        self._sig = None
        self.refresh()

    def _head(self, text: str, key: str) -> QLabel:
        lab = QLabel(text)
        lab.setStyleSheet(f"color:{T(key)}; font-weight:bold; padding:{px(6)}px 0 {px(2)}px 0;")
        return lab

    def _row(self, e: dict, now: int) -> QWidget:
        info = check_info(self.checks, e)
        done = info is not None
        future = e["time"] >= now
        soon = future and e["time"] - now <= SOON_MIN * E.PT_M
        w = QFrame()
        w.setObjectName("taskRow")
        h = QHBoxLayout(w)
        h.setContentsMargins(px(6), px(5), px(4), px(5))
        h.setSpacing(px(8))
        tl = QLabel(_hm(e["time"]))
        tl.setObjectName("taskTime")
        tl.setStyleSheet(f"color:{T('accent_text' if soon else 'muted')};" + ("font-weight:bold;" if soon else ""))
        h.addWidget(tl)
        dot = QLabel("●")
        dot.setStyleSheet(f"color:{T('success' if e['type'] == 'in' else 'danger')};")
        h.addWidget(dot)
        nick = self._nick(e["acct"], e["grp"])
        who = f"<b>{e['acct']:02d}번 {e['grp']}군</b>"
        if nick:
            who += " " + _span(f"[ {html.escape(nick)} ]", "accent_text")
        who += " " + _span("접속" if e["type"] == "in" else "종료", "success" if e["type"] == "in" else "danger", True)
        if e["party"]:
            who += " 🤝"
        mid = QLabel(who)
        mid.setTextFormat(Qt.RichText)
        mid.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        tip = [f"{E.fmt_date(e['time'])} {_hm(e['time'])} 예정"]
        if e["party"]:
            tip.append("🤝 파티: " + e["party"])
        if done:
            tip.append(f"처리: {info.get('by', '')} {str(info.get('at', ''))[:16].replace('T', ' ')}")
        mid.setToolTip("\n".join(tip))
        h.addWidget(mid, 1)
        if done:      # 처리한 시각 · 정시/지연/조기
            tag, key = diff_tag(info.get("at", ""), e["time"])
            right = QLabel(f"{str(info.get('at', ''))[11:16]} " + (tag.split()[0] if tag else "처리"))   # 예: 02:14 +5분 (주황 = 지연)
            right.setToolTip(f"{tag}" if tag else "")
            right.setStyleSheet(f"color:{T(key or 'muted')};")
            h.addWidget(right)
        else:
            if future:
                right = QLabel(f"{_dur(e['time'] - now)} 후")
                right.setStyleSheet(f"color:{T('ink2')};")
            else:
                right = QLabel(f"{_dur(now - e['time'])} 지남")
                right.setStyleSheet(f"color:{T('warn')}; font-weight:bold;")
            h.addWidget(right)
        btn = QPushButton("처리됨" if done else "처리")
        btn.setObjectName("taskBtn")
        btn.setCursor(Qt.PointingHandCursor)
        btn.setToolTip("누르면 처리 취소" if done else "처리했다고 적어요 (팀 모두에게 보여요)")
        btn.clicked.connect(lambda _=False, ev=e, d=done: self._press(ev, d))
        h.addWidget(btn)
        late = not future and not done
        w.setProperty("late", late)
        if done:
            eff = QGraphicsOpacityEffect(w)
            eff.setOpacity(0.45)
            w.setGraphicsEffect(eff)
        return w
