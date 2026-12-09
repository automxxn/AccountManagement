"""PC 현황판 카드에 보일 '시간표 줄' (시간표 메뉴의 PC 현황판 · PC 조종 현황판 공용).

번호·군마다 하나: 지금 접속중인 세션 > 다음 대기 세션(오늘·내일) > 오늘 마지막으로 끝난 세션.
지연 = 시간표상 지금 접속중이어야 하는데 그 컴퓨터 실행기가 꺼져 있거나 없음 (실행기 상태를 모를 때는 지연으로 안 봄).
"""
from __future__ import annotations

from .. import schedule as E

KEYS = ("on", "late", "wait", "done")
LABEL = {"on": "접속중", "late": "지연", "wait": "대기", "done": "종료"}
COLOR = {"on": "success", "late": "danger", "wait": "ink2", "done": "faint", "none": "faint", "excluded": "faint"}


def _hm(ms: int) -> str:
    return E.local_dt(ms).strftime("%H:%M")


def _dur(ms: float) -> str:
    m = max(0, int(round(ms / E.PT_M)))
    h, mm = divmod(m, 60)
    if h and mm:
        return f"{h}시간 {mm}분"
    return f"{h}시간" if h else f"{mm}분"


def best_sessions(S, now_ms: int) -> dict:
    """{(번호, 군): 세션} — 접속중 > 가장 가까운 대기 > 가장 늦게 끝난 종료."""
    if S is None:
        return {}
    today = E.fmt_date(now_ms)
    rows = S.today(today, now_ms) + S.today(E.fmt_date(E.day_ms(today) + E.DAY_MS), now_ms)

    def rank(r):
        st = r["status"]
        return (0, r["start"]) if st == "on" else (1, r["start"]) if st == "wait" else (2, -r["end"])
    best: dict = {}
    for r in rows:
        k = (int(r["acct"]), r["grp"])
        if k not in best or rank(r) < rank(best[k]):
            best[k] = r
    return best


def pc_lines(S, best: dict, no: int, agent, now_ms: int, groups=("A", "B"), agents_known: bool = True) -> list[tuple]:
    """카드에 쓸 줄: [(key, 글, 툴팁)]. key = on / late / wait / done / none / excluded."""
    if S is None:
        return []
    used = [g for g in ("A", "B") if S.is_used(no, g)]
    if not used:
        return [("excluded", "⏸ 시간표 제외", "사용 체크가 꺼져 있어서 시간표에서 빠진 번호예요")]
    today = E.fmt_date(now_ms)
    out = []
    for g in used:
        if g not in groups:
            continue
        r = best.get((int(no), g))
        if r is None:
            if g == "A" or S.sched_list(no, g):
                out.append(("none", f"{g} 오늘·내일 일정 없음", f"{g}군: 오늘과 내일 시간표에 이 번호 세션이 없어요"))
            continue
        s, e, st = r["start"], r["end"], r["status"]
        off = agents_known and st == "on" and (agent is None or not agent.online)
        key = "late" if off else st
        day = "내일 " if st == "wait" and E.fmt_date(s) > today else ""
        mark = "○" if key == "wait" else "●" if key in ("on", "late") else ""
        text = " ".join(x for x in (g, mark, LABEL[key], f"{day}{_hm(s)}~{_hm(e)}") if x)
        if r["party"]:
            text += "  🤝"
        tip = [f"{g}군 · {LABEL[key]}",
               f"접속 {E.fmt_date(s)} {_hm(s)}  ~  종료 {E.fmt_date(e)} {_hm(e)}  ({_dur(e - s)})"]
        if st == "wait":
            tip.append("접속까지 " + _dur(s - now_ms))
        elif st == "on":
            tip.append("종료까지 " + _dur(e - now_ms))
        if r["party"]:
            tip.append("🤝 파티: " + r["party"])
        if off:
            tip.append("⚠ 접속 시간인데 이 컴퓨터 실행기가 " + ("없어요" if agent is None else "꺼져 있어요"))
        out.append((key, text, "\n".join(tip)))
    return out


def card_key(lines: list[tuple]) -> str:
    """카드 전체 상태: 지연 > 접속중 > 대기 > 종료 > 없음/제외."""
    keys = {k for k, _t, _tip in lines}
    for k in ("late", "on", "wait", "done", "none", "excluded"):
        if k in keys:
            return k
    return ""
