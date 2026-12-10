"""시간표 점검 계산 (기존 관제탑의 '패턴 점검'과 '주간 일정 · 가동·휴식'을 옮김). 화면 없이 계산만.

- analyze(S, now_ms): 앞으로 14일 시간표(파티 반영)에서 눈에 띄는 패턴 찾기
  · 같은 시각 반복: 14일 중 60% 이상이 같은 40분 안에 접속(또는 종료) → 주의, 85% 이상(5번 이상) → 위험
  · 같이 켜고 끄기: 다른 번호 두 계정의 접속·종료가 둘 다 5분 안 1번 / 둘 다 10분 안 2번 / 접속(또는 종료)만 10분 안 3번
    (파티로 묶은 계정끼리는 뺌)
  · 똑같은 가동 시간: 켜져 있는 시간 차이가 30분 안 → 주의, 10분 안 → 위험
- reshuffle(...): 한 계정의 '내일부터' 세션을 랜덤으로 앞뒤로 옮기고(가동 시간도 섞음) 원본 시간표에 씀
- rest_rows(...): 주간 가동·휴식 표
시각은 모두 한국 시간 (schedule.py 와 같음).
"""
from __future__ import annotations

import bisect
import copy
import random
import re

from . import schedule as E

M = E.PT_M
H = E.PT_H
DAY = E.DAY_MS
WIN = 40               # 같은 시각 반복: 이 분 안
RESHUFFLE_NOTE = "패턴 점검 다시 섞기"


def key_name(k: str) -> str:
    m = re.match(r"^(\d+)([AB])$", str(k))
    return f"{int(m.group(1)):02d}번 {m.group(2)}군" if m else str(k)


def _tod(ms: int) -> int:
    d = E.local_dt(ms)
    return d.hour * 60 + d.minute


def _hm(ms: int) -> str:
    return E.local_dt(ms).strftime("%H:%M")


def _md(ms: int) -> str:
    d = E.local_dt(ms)
    return f"{d.month}/{d.day} {d.strftime('%H:%M')}"


def dur_text(minutes: float) -> str:
    m = max(0, int(round(minutes)))
    h, mm = divmod(m, 60)
    if h and mm:
        return f"{h}시간 {mm}분"
    return f"{h}시간" if h else f"{mm}분"


def sessions(S, a: int, g: str) -> list[tuple[int, int]]:
    """(접속, 종료) ms 목록 (파티 반영, 접속 순)"""
    out = []
    for r in S.sched_list(a, g):
        try:
            s, e = E.session_for(r, r["d"])
        except (KeyError, TypeError, ValueError):
            continue
        if e > s:
            out.append((s, e))
    out.sort()
    return out


def used_keys(S) -> list[tuple[int, str, str]]:
    return [(a, g, f"{a}{g}") for a in S.all_nums() for g in ("A", "B") if S.is_used(a, g)]


def party_links(S, today: str) -> tuple[set, set]:
    """(파티로 묶인 계정 짝 'k1|k2', 파티를 따라가는 계정)"""
    pairs, follow = set(), set()
    for P in S.PARTIES or []:
        if P.get("on") is False or (P.get("until") and P["until"] < today):
            continue
        mem = list(P.get("members") or [])
        for x in mem:
            for y in mem:
                if x != y:
                    pairs.add(f"{x}|{y}")
        for x in (mem if P.get("basis") != "leader" else [m for m in mem if m != P.get("leader")]):
            follow.add(x)
    return pairs, follow


def _best_win(vals: list[int]) -> tuple[int, int]:
    best = (0, 0)
    for a in vals:
        n = sum(1 for x in vals if (x - a + 1440) % 1440 <= WIN)
        if n > best[0]:
            best = (n, a)
    return best


def analyze(S, now_ms: int) -> dict:
    """{'F': [찾은 것], 'keys': [...], 'S': {키: [(s,e)]}, 'follow': set, 'flagged': set}
    찾은 것 = {lvl: high/mid, keys, kind: time/dur/pair, hits: set(ms), title, detail}"""
    T0 = E.day_ms(E.fmt_date(now_ms))
    T1 = T0 + 14 * DAY
    keys = used_keys(S)
    SS = {k: [x for x in sessions(S, a, g) if T0 <= x[0] < T1] for a, g, k in keys}
    pairs, follow = party_links(S, E.fmt_date(now_ms))
    F = []
    for a, g, k in keys:
        L = SS[k]
        n = len(L)
        if n < 4:
            continue
        for ty, lab in ((0, "접속"), (1, "종료")):
            cnt, start = _best_win([_tod(x[ty]) for x in L])
            need = max(4, -(-n * 6 // 10))
            if cnt >= need:
                hits = {x[ty] for x in L if (_tod(x[ty]) - start + 1440) % 1440 <= WIN}
                end = (start + WIN) % 1440
                F.append({"lvl": "high" if (cnt >= -(-n * 85 // 100) and n >= 5) else "mid", "keys": [k], "kind": "time",
                          "hits": hits, "title": f"매일 거의 같은 시각에 {lab}",
                          "detail": f"앞으로 {n}번 중 {cnt}번이 {start // 60:02d}:{start % 60:02d}~{end // 60:02d}:{end % 60:02d} "
                                    f"사이(40분 안)에 {lab}해요."})
        du = [(e - s) / M for s, e in L]
        mn, mx = min(du), max(du)
        if mx - mn <= 30:
            F.append({"lvl": "high" if mx - mn <= 10 else "mid", "keys": [k], "kind": "dur", "hits": set(),
                      "title": "가동 시간이 매번 거의 같음",
                      "detail": f"앞으로 {n}번 모두 {dur_text(mn)}~{dur_text(mx)} 사이로 켜져 있어요 (차이 {round(mx - mn)}분)."})
    # 같이 켜고 끄기 (다른 번호끼리)
    starts = {k: [x[0] for x in SS[k]] for _a, _g, k in keys}
    ends = {k: sorted(x[1] for x in SS[k]) for _a, _g, k in keys}
    for i in range(len(keys)):
        a1, _g1, k1 = keys[i]
        L1 = SS[k1]
        if not L1:
            continue
        for j in range(i + 1, len(keys)):
            a2, _g2, k2 = keys[j]
            L2 = SS[k2]
            if a1 == a2 or not L2 or f"{k1}|{k2}" in pairs:
                continue
            cs = ce = cb = cb5 = 0
            hits, ex = set(), []
            st2, en2 = starts[k2], ends[k2]
            for xs, xe in L1:
                lo = bisect.bisect_left(st2, xs - 10 * M)
                hi = bisect.bisect_right(st2, xs + 10 * M)
                for ys, ye in L2[lo:hi]:
                    cs += 1
                    hits.update((xs, ys))
                    ex.append(f"접속 {_md(xs)} · {_hm(ys)}")
                    if abs(xe - ye) <= 10 * M:
                        cb += 1
                    if abs(xs - ys) <= 5 * M and abs(xe - ye) <= 5 * M:
                        cb5 += 1
                lo = bisect.bisect_left(en2, xe - 10 * M)
                hi = bisect.bisect_right(en2, xe + 10 * M)
                for ye in en2[lo:hi]:
                    ce += 1
                    hits.update((xe, ye))
                    ex.append(f"종료 {_md(xe)} · {_hm(ye)}")
            if cb5 >= 1 or cb >= 2 or cs >= 3 or ce >= 3:
                parts = []
                if cb:
                    parts.append(f"접속과 종료가 둘 다 10분 안으로 붙은 날이 {cb}번")
                if cs - cb > 0 or (not cb and cs):
                    parts.append(f"접속이 10분 안으로 붙은 게 {cs}번")
                if ce - cb > 0 or (not cb and ce):
                    parts.append(f"종료가 10분 안으로 붙은 게 {ce}번")
                F.append({"lvl": "high" if (cb >= 2 or cs + ce >= 5) else "mid", "keys": [k1, k2], "kind": "pair",
                          "hits": hits, "title": "같이 켜고 끄는 것처럼 보임",
                          "detail": f"앞으로 14일 동안 {', '.join(parts)} 있어요. ("
                                    + " / ".join(ex[:4]) + (" …" if len(ex) > 4 else "") + ")"})
    F.sort(key=lambda f: 0 if f["lvl"] == "high" else 1)
    return {"F": F, "keys": [k for _a, _g, k in keys], "S": SS, "follow": follow,
            "flagged": {k for f in F for k in f["keys"]}}


def mode_for(R: dict, k: str) -> str:
    """다시 섞기 방식: 시각만(time) / 가동 시간만(dur) / 둘 다(both)"""
    kinds = {"dur" if f["kind"] == "dur" else "time" for f in R["F"] if k in f["keys"]}
    return "both" if len(kinds) != 1 else next(iter(kinds))


# ---------------------------------------------------------------- 다시 섞기
def _raw_slot(sched: dict, a: int, g: str) -> list[dict]:
    """원본 시간표에서 그 번호·군의 기록들 (그 자리에서 고칠 수 있는 dict 그대로)"""
    ek = f"{a}_{g}"
    if isinstance(sched.get(ek), list):
        return list(sched[ek])
    base = sched.get(str(a)) or []
    if g == "A":
        return [r for r in base if not r.get("grp") or r.get("grp") == "A"]
    return [r for r in base if r.get("grp") == "B"]


def reshuffle(sched: dict, S, key: str, from_date: str, mode: str, settings: dict, rnd=None) -> tuple[dict, int, int]:
    """key(예 '12A')의 from_date부터 세션을 25분~1시간 50분씩 앞뒤로 옮기고(mode가 dur/both면 가동 시간도 섞음).
    지키는 것: 가동 시간 기준(opMin~opMax), 자기 세션 사이 1시간, 같은 번호 다른 군과 겹치지 않기(전환 간격),
    다른 계정 접속·종료와 11분 이상. (새 시간표, 전체 수, 바꾼 수)"""
    rnd = rnd or random.Random()
    m = re.match(r"^(\d+)([AB])$", key)
    if not m:
        raise ValueError("계정 키가 이상해요")
    a, g = int(m.group(1)), m.group(2)
    new = copy.deepcopy(sched)
    st = E.abs_settings(settings)
    op_lo, op_hi = float(st["opMin"]) * 60, float(st["opMax"]) * 60
    sw = float(st.get("swMin", 15)) if st.get("swOn") else 15.0
    from_ms = E.day_ms(from_date)
    # 다른 계정들의 접속·종료 시각 (파티 반영)
    others = []
    for a2, g2, k2 in used_keys(S):
        if k2 == key:
            continue
        for s, e in sessions(S, a2, g2):
            if e >= from_ms - DAY:
                others += [s, e]
    others.sort()
    other_g = "B" if g == "A" else "A"
    blocks = sessions(S, a, other_g) if S.is_used(a, other_g) else []   # 같은 번호 다른 군 (겹치면 안 됨)

    def near_other(t: int) -> bool:
        i = bisect.bisect_left(others, t - 11 * M)
        return i < len(others) and others[i] <= t + 11 * M

    def hits_block(s: int, e: int) -> bool:
        return any(s < be + sw * M and e + sw * M > bs for bs, be in blocks)

    recs = _raw_slot(new, a, g)
    sess = []
    for r in recs:
        try:
            s, e = E.session_for(r, r["d"])
        except (KeyError, TypeError, ValueError):
            continue
        sess.append([s, e, r])
    sess.sort(key=lambda x: x[0])
    total = changed = 0
    for i, (s0, e0, r) in enumerate(sess):
        if s0 < from_ms:
            continue
        total += 1
        prev_end = sess[i - 1][1] if i > 0 else None
        next_start = sess[i + 1][0] if i + 1 < len(sess) else None
        L0 = (e0 - s0) / M
        for _try in range(80):
            s, L = s0, L0
            if mode in ("time", "both"):
                s = s0 + int(rnd.choice((-1, 1)) * rnd.uniform(25, 110)) * M
            if mode in ("dur", "both"):
                L = rnd.uniform(op_lo, op_hi)          # 가동 시간 기준 안에서 새로
                if abs(L - L0) < 20 and op_hi - op_lo > 60:
                    continue
            elif not (op_lo <= L <= op_hi):
                L = L0
            e = s + int(L) * M
            if s < from_ms:
                continue
            if prev_end is not None and s < prev_end + H:
                continue
            if next_start is not None and e > next_start - H:
                continue
            if hits_block(s, e) or near_other(s) or near_other(e):
                continue
            extra = {k: v for k, v in r.items() if k not in ("d", "w", "in", "out", "next", "up", "grp", "_ck", "_pt")}
            nr = E.pt_rec(s, e, g, extra)
            if "grp" not in r:
                nr.pop("grp", None)
            r.clear()
            r.update(nr)
            sess[i][0], sess[i][1] = s, e
            changed += 1
            break
    return new, total, changed


# ---------------------------------------------------------------- 주간 가동·휴식
def rest_rows(S, accts: list[int], groups, w_start: int, w_end: int) -> list[dict]:
    """번호·군마다: 이 주 세션 순서(가동 · 휴식), 평균 가동·휴식, 가장 짧은 휴식, 합계 (모두 ms)"""
    rows = []
    for a in accts:
        for g in groups:
            if not S.is_used(a, g):
                continue
            L = sessions(S, a, g)
            idx = [i for i, (s, e) in enumerate(L) if s < w_end and e > w_start]
            if not idx:
                continue
            seq, run, rest = [], [], []
            for j, i in enumerate(idx):
                s, e = L[i]
                if i > 0:
                    r = s - L[i - 1][1]
                    if j > 0 or L[i - 1][1] > w_start - 7 * DAY:
                        seq.append(("rest", r, j == 0))
                        if s >= w_start:
                            rest.append(r)
                if s >= w_start:
                    run.append(e - s)
                seq.append(("run", s, e))
            last = idx[-1]
            if last + 1 < len(L) and L[last][1] < w_end:
                r = L[last + 1][0] - L[last][1]
                seq.append(("rest", r, False))
                rest.append(r)
            rows.append({"acct": a, "grp": g, "seq": seq, "run": run, "rest": rest})
    return rows


# ================================================================ 전체 모양 검사 (관제탑 v7.7 shapeAnalyze, 7항목 · 30일)
SHAPE_DAYS = 30


def js_fixed(x: float, n: int) -> str:
    """JS 의 x.toFixed(n) (정확히 가운데면 올림)"""
    from decimal import Decimal, ROUND_HALF_UP
    return str(Decimal(x).quantize(Decimal(1).scaleb(-n), rounding=ROUND_HALF_UP))


def _sd(arr: list) -> float:
    m = sum(arr) / len(arr)
    return (sum((c - m) * (c - m) for c in arr) / len(arr)) ** 0.5


def shape_sessions(S, t0: int) -> tuple[list, dict]:
    """(keys, {키: [(s,e)]}) — 사용 중인 번호·군의 파티 반영 세션 중 시작이 [t0, t0+30일)"""
    keys = used_keys(S)
    t1 = t0 + SHAPE_DAYS * DAY
    return keys, {k: [x for x in sessions(S, a, g) if t0 <= x[0] < t1] for a, g, k in keys}


def shape_analyze(S, t0: int) -> list[dict]:
    """[{lvl: ok/mid, title, detail, chart}] — chart: ('bars', 값, 글, 설명, 강조) / ('dots', [(값, 설명)], 아래, 위) / None"""
    keys, SS = shape_sessions(S, t0)
    st = S.ST
    sp = max(1, E._num(st.get("spMin"), 4))
    sp = int(sp) if float(sp).is_integer() else sp
    op_lo, op_hi = E._num(st.get("opMin"), 10) * 60, E._num(st.get("opMax"), 18) * 60

    def h_tx(m):
        return js_fixed(m / 60, 1) + "시간"

    def num_tx(v):
        v = float(v)
        return str(int(v)) if v.is_integer() else str(v)
    ev, per = [], []
    for a, g, k in keys:
        L = SS.get(k) or []
        if not L:
            continue
        for s, e in L:
            ev.append((s, a))
            ev.append((e, a))
        lens = [(e - s) / M for s, e in L]
        rest = [v for v in ((L[i + 1][0] - L[i][1]) / M for i in range(len(L) - 1)) if v >= 0]
        per.append({"k": k, "n": len(L), "lens": lens, "len": sum(lens) / len(lens),
                    "rest": (sum(rest) / len(rest)) if rest else None})
    ev.sort(key=lambda x: x[0])
    near = []
    for i in range(len(ev)):
        d = float("inf")
        for j in range(i - 1, -1, -1):
            dd = (ev[i][0] - ev[j][0]) / M
            if dd >= d:
                break
            if ev[j][1] != ev[i][1]:
                d = dd
                break
        for j in range(i + 1, len(ev)):
            dd = (ev[j][0] - ev[i][0]) / M
            if dd >= d:
                break
            if ev[j][1] != ev[i][1]:
                d = dd
                break
        if d < float("inf"):
            near.append(d)
    F = []
    # ① 접속·종료끼리 간격
    if len(near) >= 20:
        close = sum(1 for d in near if d < sp)
        same = sum(1 for d in near if d < 1)
        share = close / len(near)
        pct = js_fixed(share * 100, 1)
        edges = sorted(x for x in set([0, 1, 5, 10, sp, 30, 60]) if x <= 60) + [float("inf")]
        cnt, labs, tips, hot = [], [], [], []
        for i in range(len(edges) - 1):
            lo, hi = edges[i], edges[i + 1]
            c = sum(1 for d in near if lo <= d < hi)
            lb = "같은 분" if hi == 1 else (f"{num_tx(lo)}분+" if hi == float("inf") else
                                          (f"{num_tx(lo)}분" if hi - lo == 1 else f"{num_tx(lo)}~{num_tx(hi - 1)}분"))
            cnt.append(c)
            labs.append(lb)
            tips.append(f"{lb}: {c}곳 ({js_fixed(c / len(near) * 100, 1)}%)")
            hot.append(hi <= sp)
        span = max(1, (ev[-1][0] - ev[0][0]) / M)
        exp_s = 1 - __import__("math").exp(-2 * sp * len(ev) / span)
        ex = js_fixed(exp_s * 100, 0)
        ratio = share / exp_s if exp_s > 0 else 1
        lvl = "mid" if (ratio < 0.5 or ratio > 1.3) else "ok"
        if ratio < 0.5:
            dt = (f"{sp}분 안으로 붙은 곳이 {pct}%({close}곳)예요. 이 정도 개수면 아무렇게나 흩어도 약 {ex}%는 붙는데 그보다 훨씬 적어서, "
                  f"자로 잰 듯 너무 깔끔해 보여요 → 시간표 짜기에서 [겹침 남기기]를 켜 보세요.")
        elif ratio > 1.3:
            dt = (f"{sp}분 안으로 붙은 곳이 {pct}%({close}곳)예요. 아무렇게나 흩었을 때(약 {ex}%)보다 많아서 한꺼번에 몰리는 모양이에요 "
                  f"→ [겹침 남기기]를 끄거나 비율을 낮춰 보세요.")
        else:
            dt = f"{sp}분 안으로 붙은 곳이 {pct}%({close}곳)예요. 이 개수면 아무렇게나 흩어도 약 {ex}%는 붙어서, 자연스러운 정도예요."
        if same:
            dt += f" (같은 분에 겹친 곳 {same}곳)"
        F.append({"lvl": lvl, "title": "접속·종료끼리 간격", "detail": dt, "chart": ("bars", cnt, labs, tips, hot),
                  "note": f"보라 = 동작 사이 최소 간격({sp}분)보다 가까운 것 · 막대에 마우스를 올리면 개수"})
    # ② 번호마다 가동·휴식 시간 차이
    P = [p for p in per if p["n"] >= 3]
    if len(P) >= 4:
        lm = [p["len"] for p in P]
        lsd, mn, mx = _sd(lm), min(lm), max(lm)
        F.append({"lvl": "mid" if lsd < 12 else "ok", "title": "번호마다 가동 시간 차이",
                  "detail": (f"모든 번호의 평균 가동 시간이 {h_tx(mn)}~{h_tx(mx)} 사이로 거의 같아요. 한 사람이 같은 습관으로 다 돌리는 것처럼 "
                             f"보일 수 있어요 → [번호마다 성향]을 켜 보세요." if lsd < 12 else
                             f"번호마다 평균 가동 시간이 {h_tx(mn)}~{h_tx(mx)} 사이로 서로 달라요. 번호마다 습관이 다른 모양이에요."),
                  "chart": ("dots", [(p["len"], f"{key_name(p['k'])} 평균 {h_tx(p['len'])}") for p in P], op_lo, op_hi),
                  "note": "점 하나 = 번호(군) 하나의 평균 가동 시간 · 마우스를 올리면 번호"})
        PR = [p for p in P if p["rest"] is not None]
        if len(PR) >= 4:
            rm = [p["rest"] for p in PR]
            rsd, a, b = _sd(rm), min(rm), max(rm)
            F.append({"lvl": "mid" if rsd < 12 else "ok", "title": "번호마다 휴식 시간 차이",
                      "detail": (f"모든 번호의 평균 휴식이 {h_tx(a)}~{h_tx(b)} 사이로 거의 같아요 → [번호마다 성향]을 켜 보세요." if rsd < 12
                                 else f"번호마다 평균 휴식이 {h_tx(a)}~{h_tx(b)} 사이로 서로 달라요."),
                      "chart": ("dots", [(p["rest"], f"{key_name(p['k'])} 평균 {h_tx(p['rest'])}") for p in PR], a, b),
                      "note": "점 하나 = 번호(군) 하나의 평균 휴식(종료 → 다음 접속)"})
    # ②-1 번호마다 리듬 · ②-2 켜는 주기
    RH = []
    for a, g, k in keys:
        L = SS.get(k) or []
        if len(L) < 5:
            continue
        c = [(L[i + 1][0] - L[i][0]) / M for i in range(len(L) - 1)]
        RH.append({"k": k, "sd": _sd(c), "avg": sum(c) / len(c)})
    if len(RH) >= 4:
        sds = sorted(x["sd"] for x in RH)
        med = sds[len(sds) // 2]
        flat = sum(1 for x in RH if x["sd"] < 60)

        def m_tx(m):
            return f"{E.js_round(m)}분" if m < 90 else js_fixed(m / 60, 1) + "시간"
        F.append({"lvl": "mid" if med < 60 else "ok", "title": "번호마다 리듬이 너무 일정함",
                  "detail": (f"번호 하나 안에서 접속 → 다음 접속 간격이 매번 거의 같아요 (흔들림 보통 {m_tx(med)}, {len(RH)}개 중 {flat}개가 "
                             f"1시간 미만). 주간 일정에서 계단처럼 보이는 모양이에요 → 시간표 짜기에서 [가끔 변칙]을 켜 보세요." if med < 60 else
                             f"번호 하나 안에서 접속 → 다음 접속 간격이 매번 충분히 달라요 (흔들림 보통 {m_tx(med)}"
                             + (f", 1시간 미만인 번호 {flat}개" if flat else "") + ")."),
                  "chart": ("dots", [(x["sd"], f"{key_name(x['k'])} 흔들림 {m_tx(x['sd'])}") for x in RH], 0, max([180] + sds)),
                  "note": "점 하나 = 번호(군) 하나의 \"접속 → 다음 접속 간격\"이 매번 얼마나 흔들리는지 (왼쪽일수록 매일 같은 리듬)"})
        cy = [x["avg"] for x in RH]
        csd, a, b = _sd(cy), min(cy), max(cy)
        d24 = sum(1 for x in RH if abs(x["avg"] - 1440) <= 60)
        bad = csd < 90 or d24 / len(RH) > 0.4
        F.append({"lvl": "mid" if bad else "ok", "title": "번호마다 켜는 주기",
                  "detail": (f"번호 {len(RH)}개가 평균 {h_tx(a)}~{h_tx(b)}마다 접속하고, {d24}개가 하루(24시간 ±1시간) 주기예요. 모든 번호가 같은 "
                             f"주기로 도는 공통점이 보여요 → 시간표 짜기에서 [캐릭터 휴식]을 끄고 [번호마다 성향]을 켜면 번호마다 휴식 습관이 달라져요."
                             if bad else f"번호마다 평균 {h_tx(a)}~{h_tx(b)}마다 접속해서 주기가 서로 달라요 (하루 주기인 번호 {d24}개)."),
                  "chart": ("dots", [(x["avg"], f"{key_name(x['k'])} 평균 {h_tx(x['avg'])}마다 접속") for x in RH], min(1200, a), max(1680, b)),
                  "note": "점 하나 = 번호(군) 하나가 평균 몇 시간마다 다시 접속하는지"})
    # ③ 가동 시간이 기준 끝에 몰림
    all_len = [v for p in per for v in p["lens"]]
    if len(all_len) >= 20:
        edge = sum(1 for v in all_len if abs(v - op_lo) <= 3 or abs(v - op_hi) <= 3)
        s_ = edge / len(all_len)
        o1, o2 = num_tx(E._num(st.get("opMin"), 10)), num_tx(E._num(st.get("opMax"), 18))
        F.append({"lvl": "mid" if s_ > 0.2 else "ok", "title": "가동 시간이 기준 끝에 몰림",
                  "detail": (f"세션 {len(all_len)}개 중 {edge}개({js_fixed(s_ * 100, 0)}%)가 딱 {o1}시간 또는 {o2}시간(±3분)이에요. "
                             f"기준 끝에서 잘린 것처럼 보여요." if s_ > 0.2 else
                             f"딱 {o1}시간·{o2}시간(±3분)으로 끝나는 세션은 {edge}개({js_fixed(s_ * 100, 0)}%)라 괜찮아요."),
                  "chart": None, "note": ""})
    # ④ 시간대별 접속·종료 수
    if len(ev) >= 48:
        hr = [0] * 24
        for t, _a in ev:
            hr[E.local_dt(t).hour] += 1
        avg = len(ev) / 24
        mx, mn = max(hr), min(hr)
        hb, hq = hr.index(mx), hr.index(mn)
        bad = mx > avg * 2.2 or mn < avg * 0.25
        F.append({"lvl": "mid" if bad else "ok", "title": "시간대별 접속·종료 수",
                  "detail": (f"{hb}시대({mx}번)에 몰리고 {hq}시대({mn}번)는 비어 있어요. 시간대별로 고르지 않아요." if bad else
                             f"가장 많은 {hb}시대 {mx}번, 가장 적은 {hq}시대 {mn}번이에요. 한 시간대에 크게 몰리거나 비지는 않았어요."),
                  "chart": ("bars", hr, [f"{i}시" if i % 6 == 0 else "" for i in range(24)], [f"{i}시대: {v}번" for i, v in enumerate(hr)], None),
                  "note": "막대 하나 = 한 시간 (0시 ~ 23시) · 30일 동안 접속·종료를 합친 횟수"})
    return F
