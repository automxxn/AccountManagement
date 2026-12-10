"""PC 현황판 카드에 보일 '시간표 줄' (시간표 메뉴의 PC 현황판 · PC 조종 현황판 공용).

번호·군마다 하나: 지금 접속할 시간인 세션 > 다음 세션(오늘·내일) > 오늘 마지막으로 끝난 세션.
접속할 시간이면 초록색(●), 아니면 어둡게(○). 시간표만 보고 정한다.
"""
from __future__ import annotations

from .. import schedule as E

LABEL = {"on": "접속할 시간", "wait": "다음 접속", "done": "오늘 끝남"}
COLOR = {"late": "warn", "on": "success", "wait": "muted", "done": "faint", "none": "faint", "excluded": "faint"}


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
    for k in ("late", "on", "wait", "done", "none", "excluded"):
        if k in keys:
            return k
    return ""


# ================================================================ 처리할 일 (기존 관제탑의 '처리할 일 · 지연'을 옮김)
LATE_WINDOW = 6 * E.PT_H       # 지난 일정 중 이 시간 안의 것만 '처리 지연'으로 봄
DAY_AHEAD = 24 * E.PT_H        # 다음 일정은 24시간 안


def check_key(ds: str, acct: int, grp: str, typ: str) -> str:
    """관제탑과 같은 키: A군 '날짜|7|in', B군 '날짜|7_B|out'"""
    ak = str(int(acct)) if grp in ("", "A") else f"{int(acct)}_{grp}"
    return f"{ds}|{ak}|{typ}"


def chk_stale(info: dict, tm_ms: int) -> bool:
    """처리한 뒤에 그 일정 시각이 크게 바뀌었으면(파티 수정·시간표 다시 짜기) 예전 체크를 새 일정에 쓰지 않음.
    새 체크(tm 있음): 일정 시각과 60분 넘게 다르면 다른 일정. 예전 체크: 일정보다 6시간 넘게 먼저 처리했으면 다른 일정."""
    if not info or not tm_ms:
        return False
    if info.get("tm"):
        x = E.abs_ms(info["tm"])
        return x == x and abs(x - tm_ms) > 60 * E.PT_M
    if info.get("at"):
        x = E.abs_ms(str(info["at"])[:16])
        return x == x and x < tm_ms - 6 * E.PT_H
    return False


def check_info(checks: dict, ev: dict) -> dict | None:
    info = checks.get(ev["key"])
    return None if (info is None or chk_stale(info, ev["time"])) else info


def all_events(S, now_ms: int) -> list[dict]:
    """어제·오늘·내일 시간표의 접속·종료를 하나씩 (사용 중인 A·B 모두). 시각 순."""
    if S is None:
        return []
    today = E.fmt_date(now_ms)
    t0 = E.day_ms(today)
    dates = (E.fmt_date(t0 - E.DAY_MS), today, E.fmt_date(t0 + E.DAY_MS))
    ev = []
    for a in S.all_nums():
        for g in ("A", "B"):
            if not S.is_used(a, g):
                continue
            for rec in S.sched_list(a, g):
                ds = rec["d"]
                if ds not in dates:
                    continue
                s, e = E.session_for(rec, ds)
                ck = rec.get("_ck") or ds
                party = (rec.get("_pt") or {}).get("name") or ""
                for typ, t in (("in", s), ("out", e)):
                    ev.append({"acct": int(a), "grp": g, "type": typ, "time": t, "ds": ck, "party": party,
                               "key": check_key(ck, a, g, typ)})
    ev.sort(key=lambda x: (x["time"], x["acct"], x["grp"]))
    return ev


def late_counts(S, checks: dict, now_ms: int, events: list | None = None) -> dict:
    """{번호: 처리 안 한 지난 일정 수 (6시간 안)}"""
    out: dict = {}
    for e in (events if events is not None else all_events(S, now_ms)):
        if e["time"] < now_ms and now_ms - e["time"] <= LATE_WINDOW and not check_info(checks, e):
            out[e["acct"]] = out.get(e["acct"], 0) + 1
    return out


def diff_tag(at: str, planned_ms: int) -> tuple[str, str]:
    """처리 시각 vs 예정 시각 → ('+5분 지연', 'warn') / ('-3분 조기', 'accent_text') / ('정시', 'success')"""
    x = E.abs_ms(str(at)[:16]) if at else float("nan")
    if x != x:
        return "", ""
    m = round((x - planned_ms) / E.PT_M)

    def hm(v):
        return f"{v // 60}시간" + (f"{v % 60}분" if v % 60 else "") if v >= 60 else f"{v}분"
    if m >= 1:
        return f"+{hm(m)} 지연", "warn"
    if m <= -1:
        return f"-{hm(-m)} 조기", "accent_text"
    return "정시", "success"


# ================================================================ 다 꺼졌을 때: 고른 시각부터 무엇을 어떤 순서로 켤지
CATCH_ORDERS = ("원래 접속 시각순", "남은 시간 많은 순", "번호순")


def catchup_plan(S, t_ms: int, skip_ms: float, gap_ms: float, ahead_ms: float, order: int = 0) -> dict:
    """모든 PC가 꺼져 있다고 보고, 고른 시각 t부터 할 일.
    - 그 시각에 접속해 있어야 하는 세션: 켤 차례(t부터 gap 간격, 예정 접속 시각과는 gap만큼 비켜서)에
      남은 시간이 skip 이상이면 '켜기', 아니면 '건너뜀'(종료는 시간표 그대로라 켜 봐야 금방 꺼야 해서).
    - 같은 번호의 A·B가 둘 다 접속 시간이면 남은 시간이 긴 쪽만 (한 PC에 하나만 켤 수 있음).
    - 같은 파티는 붙여서 켬 (첫 멤버 차례에 나머지가 바로 뒤따라감).
    - t 뒤 ahead 안에 시간표대로 접속할 것은 '예정'.
    반환 {"now": [...], "skip": [...], "plan": [...], "steps": [...]} — steps = now + plan 시각순."""
    if S is None:
        return {"now": [], "skip": [], "plan": [], "steps": []}
    d0 = E.fmt_date(t_ms)
    t0 = E.day_ms(d0)
    rows, seen = [], set()
    for ds in (d0, E.fmt_date(t0 + E.DAY_MS), E.fmt_date(t0 + 2 * E.DAY_MS)):
        for r in S.today(ds, t_ms):
            k = (int(r["acct"]), r["grp"], r["start"])
            if k not in seen:
                seen.add(k)
                rows.append(r)
    by_key: dict = {}
    for r in rows:
        by_key.setdefault((int(r["acct"]), r["grp"]), []).append(r)
    for lst in by_key.values():
        lst.sort(key=lambda r: r["start"])

    def next_of(a, g, after):
        for r in by_key.get((a, g), []):
            if r["start"] > after:
                return r
        return None

    active = [r for r in rows if r["start"] <= t_ms < r["end"]]
    skip: list = []
    best: dict = {}
    for r in active:
        a = int(r["acct"])
        if a not in best or r["end"] > best[a]["end"]:
            if a in best:
                skip.append(dict(best[a], why="pc"))
            best[a] = r
        else:
            skip.append(dict(r, why="pc"))
    cand = list(best.values())
    if order == 1:
        cand.sort(key=lambda r: (-r["end"], r["start"], int(r["acct"]), r["grp"]))
    elif order == 2:
        cand.sort(key=lambda r: (int(r["acct"]), r["grp"]))
    else:
        cand.sort(key=lambda r: (r["start"], int(r["acct"]), r["grp"]))
    # 파티 붙이기
    grouped, done = [], set()
    for r in cand:
        if id(r) in done:
            continue
        mates = [r] + ([x for x in cand if x is not r and r["party"] and x["party"] == r["party"]])
        for x in mates:
            if id(x) not in done:
                done.add(id(x))
                grouped.append(x)
    plan = [dict(r, at=r["start"]) for r in rows if t_ms < r["start"] <= t_ms + ahead_ms]
    plan.sort(key=lambda r: (r["start"], int(r["acct"]), r["grp"]))
    fixed = [p["start"] for p in plan]
    now, cur = [], t_ms
    for r in grouped:
        at = cur
        moved = True
        while moved:
            moved = False
            for p in fixed:
                if abs(p - at) < gap_ms:
                    at = p + gap_ms
                    moved = True
        if r["end"] - at < skip_ms:
            skip.append(dict(r, why="short", at=at))
            continue
        now.append(dict(r, at=at))
        cur = at + gap_ms
    for x in skip:
        x["next"] = next_of(int(x["acct"]), x["grp"], x["end"] - 1)
    skip.sort(key=lambda r: (int(r["acct"]), r["grp"]))
    steps = sorted([dict(x, kind="now") for x in now] + [dict(x, kind="plan") for x in plan],
                   key=lambda x: (x["at"], 0 if x["kind"] == "plan" else 1))
    return {"now": now, "skip": skip, "plan": plan, "steps": steps}
