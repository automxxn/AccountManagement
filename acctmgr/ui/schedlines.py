"""PC 현황판 카드에 보일 '시간표 줄' (시간표 메뉴의 PC 현황판 · PC 조종 현황판 공용).

번호·군마다 하나: 지금 접속할 시간인 세션 > 다음 세션(오늘·내일) > 오늘 마지막으로 끝난 세션.
접속할 시간이면 초록색(●), 아니면 어둡게(○). 시간표만 보고 정한다.
"""
from __future__ import annotations

from .. import schedule as E

LABEL = {"on": "접속할 시간", "wait": "다음 접속", "done": "오늘 끝남"}
COLOR = {"on": "success", "wait": "muted", "done": "faint", "none": "faint", "excluded": "faint"}


def _hm(ms: int) -> str:
    return E.local_dt(ms).strftime("%H:%M")


def _dur(ms: float) -> str:
    m = max(0, int(round(ms / E.PT_M)))
    h, mm = divmod(m, 60)
    if h and mm:
        return f"{h}시간 {mm}분"
    return f"{h}시간" if h else f"{mm}분"


def best_sessions(S, now_ms: int) -> dict:
    """{(번호, 군): 세션} — 지금 접속할 시간인 것 > 가장 가까운 다음 것 > 가장 늦게 끝난 것."""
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


def pc_lines(S, best: dict, no: int, now_ms: int, groups=("A", "B")) -> list[tuple]:
    """카드에 쓸 줄: [(key, 글, 툴팁)]. key = on(접속할 시간) / wait / done / none / excluded."""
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
        day = "내일 " if E.fmt_date(s) > today else ""
        text = f"{g} {'●' if st == 'on' else '○'} {day}{_hm(s)}~{_hm(e)}"
        if r["party"]:
            text += "  🤝"
        tip = [f"{g}군 · {LABEL[st]}",
               f"접속 {E.fmt_date(s)} {_hm(s)}  ~  종료 {E.fmt_date(e)} {_hm(e)}  ({_dur(e - s)})"]
        if st == "wait":
            tip.append("접속까지 " + _dur(s - now_ms))
        elif st == "on":
            tip.append("종료까지 " + _dur(e - now_ms))
        if r["party"]:
            tip.append("🤝 파티: " + r["party"])
        out.append((st, text, "\n".join(tip)))
    return out


def card_key(lines: list[tuple]) -> str:
    """카드 전체: 한 군이라도 접속할 시간이면 on, 아니면 그다음 것."""
    keys = {k for k, _t, _tip in lines}
    for k in ("on", "wait", "done", "none", "excluded"):
        if k in keys:
            return k
    return ""
