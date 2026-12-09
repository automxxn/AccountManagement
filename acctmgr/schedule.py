# -*- coding: utf-8 -*-
"""시간표 계산 (기존 관제탑의 '오늘 일정 · 파티 맞춤'과 '고정 시간표 짜기'를 그대로 옮긴 것).

결과가 기존 관제탑과 같아야 하므로 계산 방식은 바꾸지 않는다 (참고: AM_시간표_이주 폴더의 참고코드).
- 시각은 모두 한국 시간(KST, UTC+9). 파티 계산은 JS Date 의 epoch ms 를 그대로 흉내 낸다.
- 난수(evHash = FNV-1a 32bit, absRng = mulberry32)는 32bit 정수 연산을 정확히 흉내 낸다.
- 시간표: {"7": [기록...], "7_B": [기록...]}, 기록 = {"d","w","in","out","next","up","grp"}
- 사용 체크: {"7": {"A_use": "사용", "B_use": "미사용"}}
- 파티: 기존 관제탑 저장 형식 그대로 (id, name, members, basis, leader, from, until, offMin, offMax, overlapH, seed, on, keep, keepAt)
"""
import math
from datetime import datetime, timedelta, date

KST_MS = 9 * 3600000
PT_H, PT_M = 3600000, 60000
DAY_MS = 86400000
_EPOCH_D = date(1970, 1, 1)
WD_JS = ['일', '월', '화', '수', '목', '금', '토']   # JS getDay() 순서


# ---------------------------------------------------------------- 32bit 정수 흉내
def u32(x):
    return x & 0xFFFFFFFF


def i32(x):
    x &= 0xFFFFFFFF
    return x - 0x100000000 if x & 0x80000000 else x


def imul(a, b):
    return i32(u32(a) * u32(b))


def ev_hash(s):
    h = 2166136261
    units = s.encode('utf-16-le')
    for i in range(0, len(units), 2):
        h ^= units[i] | (units[i + 1] << 8)
        h = u32(imul(h, 16777619))
    return h


def abs_rng(a):
    st = [a]

    def r():
        a_ = i32(st[0])
        a_ = i32(a_ + 0x6D2B79F5)
        st[0] = a_
        t = imul(a_ ^ (u32(a_) >> 15), 1 | a_)
        t = i32((t + imul(t ^ (u32(t) >> 7), 61 | t))) ^ t
        t = i32(t)
        return u32(t ^ (u32(t) >> 14)) / 4294967296
    return r


def js_round(x):
    return math.floor(x + 0.5)


# ---------------------------------------------------------------- 날짜·시각 (KST)
def day_ms(dstr):
    """'YYYY-MM-DD' 00:00 KST 의 epoch ms"""
    d = date(int(dstr[:4]), int(dstr[5:7]), int(dstr[8:10]))
    return (d - _EPOCH_D).days * DAY_MS - KST_MS


def local_dt(ms):
    return datetime(1970, 1, 1) + timedelta(milliseconds=ms + KST_MS)


def fmt_date(ms):
    return local_dt(ms).strftime('%Y-%m-%d')


def hm(s):
    a, b = s.split(':')
    return int(a) * 60 + int(b)


def abs_local(ms):
    return local_dt(ms).strftime('%Y-%m-%dT%H:%M')


def abs_ms(s):
    s = str(s)[:16]
    try:
        dt = datetime.strptime(s, '%Y-%m-%dT%H:%M')
    except ValueError:
        return float('nan')
    return int((dt - datetime(1970, 1, 1)).total_seconds() * 1000) - KST_MS


ABS_DEF = {"spMin": 4, "spMax": 11, "minRemain": 60, "minSlack": 3, "gapBefore": 60, "backMin": 2, "backMax": 5,
           "opMin": 10, "opMax": 18, "restOn": 0, "restMin": 6, "restMax": 24, "swOn": 0, "swMin": 15, "swMax": 60}


def _num(v, dflt):
    """JS 의 (+v || dflt)"""
    try:
        x = float(v)
    except (TypeError, ValueError):
        return dflt
    if x == 0 or x != x:
        return dflt
    return x


class Schedule:
    def __init__(self, data, use, parties, settings, seed_nums=()):
        self.DATA = data
        self.USE = use
        self.PARTIES = parties or []
        self.ST = dict(ABS_DEF)
        self.ST.update(settings or {})
        self.SEED = list(seed_nums)
        self._pt = None

    # ----- 사용 체크
    def is_used(self, a, g):
        return ((self.USE.get(str(a)) or {}).get(g + '_use') or '') != '미사용'

    def all_nums(self):
        s = set(int(k) for k in self.SEED)
        for k in self.DATA:
            p = str(k).split('_')[0]
            if p.isdigit():
                s.add(int(p))
        return sorted(s)

    # ----- 원본 시간표 (파티 전)
    def raw_list(self, acct, g):
        ek = '%s_%s' % (acct, g)
        if isinstance(self.DATA.get(ek), list):
            return sched_dup_ck(self.DATA[ek])
        base = self.DATA.get(str(acct)) or []
        if g == 'A':
            return sched_dup_ck([r for r in base if not r.get('grp') or r.get('grp') == 'A'])
        return sched_dup_ck([r for r in base if r.get('grp') == 'B'])

    # ----- 파티까지 적용한 시간표
    def sched_list(self, acct, g):
        if self.PARTIES:
            res = self.party_result()
            k = '%d%s' % (int(acct), g)
            if k in res:
                return res[k]
        return self.raw_list(acct, g)

    def party_result(self):
        if self._pt is None:
            self._pt = self.pt_build()
        return self._pt

    def invalidate(self):
        self._pt = None

    # ----- 파티
    def pt_raw(self, k):
        a, g = pt_split(k)
        return self.raw_list(a, g)

    def pt_compute(self, P, others_ev):
        st = self.ST
        lo = max(1, _num(st.get('spMin'), 4)) * PT_M
        op_min = _num(st.get('opMin'), 10) * PT_H
        op_max = _num(st.get('opMax'), 18) * PT_H
        frm = P.get('from')
        until = P.get('until') or '9999-12-31'
        N = _num(P.get('overlapH'), 0) * PT_H
        members = list(P.get('members') or [])
        seed = P.get('seed') or 0

        def rng(key):
            return abs_rng(ev_hash(js_str(seed) + '|' + key))

        def rand_int(r, a, b):
            return a + math.floor(r() * (b - a + 1))

        base = []
        if P.get('basis') == 'leader':
            base = [x for x in (pt_sess(r) for r in self.pt_raw(P.get('leader')))
                    if frm <= x['rec']['d'] <= until and x['e'] > x['s']]
            base.sort(key=lambda x: x['s'])
        else:
            last = frm
            for k in self.DATA:
                for r in (self.DATA[k] or []):
                    if r['d'] > last:
                        last = r['d']
            if until < last:
                last = until
            d = day_ms(frm)
            prev_e = float('-inf')
            i = 0
            while i < 70 and fmt_date(d) <= last:
                r = rng('base|' + fmt_date(d))
                day = d
                s = day + rand_int(r, 0, 1439) * PT_M
                if s < prev_e + rand_int(r, 60, 240) * PT_M:
                    s = prev_e + rand_int(r, 60, 240) * PT_M
                if not s >= day + DAY_MS:
                    e = s + rand_int(r, js_round(op_min / PT_M), js_round(op_max / PT_M)) * PT_M
                    base.append({'s': s, 'e': e, 'rec': {'d': fmt_date(d)}})
                    prev_e = e
                i += 1
                d = d + DAY_MS

        followers = [k for k in members if k != P.get('leader')] if P.get('basis') == 'leader' else members
        placed = []

        def dist(t):
            dd = float('inf')
            for x in others_ev:
                v = abs(x - t)
                if v < dd:
                    dd = v
            for x in placed:
                v = abs(x - t)
                if v < dd:
                    dd = v
            return dd

        off_min = _num(P.get('offMin'), 15)
        off_lo = max(1, off_min) * PT_M
        off_hi = max(off_min, _num(P.get('offMax'), 60)) * PT_M
        n_off = js_round((off_hi - off_lo) / PT_M)

        def pick_off(t0, sign, r0):
            best, bd = t0 + sign * off_lo, -1
            for i in range(n_off + 1):
                t = t0 + sign * (off_lo + ((r0 + i) % (n_off + 1)) * PT_M)
                dd = dist(t)
                if dd >= lo:
                    return t
                if dd > bd:
                    bd, best = dd, t
            return best

        out, stats = {}, []
        for k in followers:
            lst = []
            prev_e = float('-inf')
            for b in base:
                r = rng('%s|%s|%s' % (k, b['rec']['d'], js_str(b['s'])))
                pS = -1 if r() < .5 else 1
                pE = -1 if r() < .5 else 1
                rS = rand_int(r, 0, n_off)
                rE = rand_int(r, 0, n_off)
                combos = [[pS, pE], [-1, 1], [pS, -pE], [-pS, pE], [1, -1]]
                pick, best_score = None, float('-inf')
                for sS, sE in combos:
                    s = pick_off(b['s'], sS, rS)
                    e = pick_off(b['e'], sE, rE)
                    if s < prev_e + PT_H:
                        continue
                    du = e - s
                    ov = min(e, b['e']) - max(s, b['s'])
                    dur_ok = op_min <= du <= op_max
                    if dur_ok and ov >= N:
                        pick = (s, e)
                        break
                    score = (1e12 if dur_ok else 0) + ov
                    if score > best_score:
                        best_score, pick = score, (s, e)
                if pick is None:
                    s0 = prev_e + PT_H
                    pick = (s0, max(s0 + op_min, b['e'] + off_lo))
                s, e = pick
                if e - s > op_max:
                    e = s + op_max
                if e - s < op_min:
                    e = s + op_min
                s = js_round(s / PT_M) * PT_M
                e = js_round(e / PT_M) * PT_M
                if e <= s + PT_H:
                    continue
                placed.extend([s, e])
                prev_e = e
                lst.append({'s': s, 'e': e, 'ov': min(e, b['e']) - max(s, b['s']), 'base': b})
            out[k] = lst
        for b in base:
            a, z = b['s'], b['e']
            if P.get('basis') == 'random':
                a, z = float('-inf'), float('inf')
            for k in followers:
                x = next((q for q in out[k] if q['base'] is b), None)
                if x is None:
                    a, z = 0, 0
                    break
                a, z = max(a, x['s']), min(z, x['e'])
            stats.append({'d': b['rec']['d'], 'base': b, 'together': max(0, z - a)})
        return {'base': base, 'followers': followers, 'out': out, 'stats': stats}

    def active_parties(self):
        return [p for p in self.PARTIES if p and p.get('on') is not False and len(p.get('members') or []) >= 2]

    def others_ev(self, act=None):
        act = self.active_parties() if act is None else act
        member_set = set(k for p in act for k in p['members'])
        ev = []
        for a in self.all_nums():
            for g in ('A', 'B'):
                k = '%d%s' % (a, g)
                if k in member_set or not self.is_used(a, g):
                    continue
                for r in self.pt_raw(k):
                    x = pt_sess(r)
                    ev.extend([x['s'], x['e']])
        return ev

    def pt_build(self):
        res = {}
        act = self.active_parties()
        if not act:
            return res
        others = self.others_ev(act)
        for P in act:
            C = self.pt_compute(P, others)
            for k in C['followers']:
                g = pt_split(k)[1]
                frm, until, nw = P['from'], P.get('until') or '9999-12-31', C['out'][k]
                raw = [pt_sess(r) for r in self.pt_raw(k)]
                lst = []
                first_s = nw[0]['s'] if nw else float('inf')
                last_e = nw[-1]['e'] if nw else float('-inf')
                for x in raw:
                    d = x['rec']['d']
                    if frm <= d <= until:
                        continue
                    s, e = x['s'], x['e']
                    if d < frm and e > first_s - PT_H:
                        e = first_s - PT_H
                    if d > until and s < last_e + PT_H:
                        s = last_e + PT_H
                    if e - s < PT_H:
                        continue
                    if s == x['s'] and e == x['e']:
                        lst.append(x['rec'])
                    else:
                        lst.append(pt_rec(s, e, g, {'_pt': {'s': s, 'e': e, 'name': P.get('name'), 'id': P.get('id'), 'edge': 1},
                                                    '_ck': x['rec'].get('_ck') or d}))
                cnt = {}
                for n in nw:
                    pd = fmt_date(n['s'])
                    cnt[pd] = cnt.get(pd, 0) + 1
                    lst.append(pt_rec(n['s'], n['e'], g, {'_pt': {'s': n['s'], 'e': n['e'], 'name': P.get('name'), 'id': P.get('id')},
                                                          '_ck': pd + '~pt' + ('~%d' % cnt[pd] if cnt[pd] > 1 else '')}))
                lst.sort(key=lambda r: r['d'] + ' ' + r['in'])
                keep = P.get('keep') or {}
                res[k] = pt_apply_keep(lst, keep[k], P.get('keepAt'), g, P) if keep.get(k) else lst
            for k in (P.get('keep') or {}):
                if k not in C['followers'] and k not in res:
                    res[k] = pt_apply_keep(self.pt_raw(k), P['keep'][k], P.get('keepAt'), pt_split(k)[1], P)
        return res

    def keep_snapshot(self, P, N=None, now_ms=None):
        """파티를 고치기 직전: 멤버들의 지금 일정 중 이미 시작한 것(지난 3주)을 저장용으로 뽑음 (ptKeepSnapshot)"""
        import time
        now = int(time.time() * 1000) if now_ms is None else now_ms
        W = now - 21 * DAY_MS
        keep = {}
        fol = []
        for k in list(P.get('members') or []) + list((N or {}).get('members') or []) + list((P.get('keep') or {}).keys()):
            if k not in fol:
                fol.append(k)
        for k in fol:
            a, g = pt_split(k)
            arr = []
            for r in self.sched_list(a, g):
                s, e = session_for(r)
                if s < now and s >= W and e > s:
                    arr.append([abs_local(s), abs_local(e), r.get('_ck') or r['d']])
            if arr:
                keep[k] = arr[-60:]
        return {'keep': keep, 'keepAt': abs_local(now)}

    # ----- 오늘 일정
    def today(self, picked, now_ms, groups=('A', 'B')):
        day_start = day_ms(picked)
        day_end = day_start + DAY_MS
        prev = fmt_date(day_start - DAY_MS)
        rows = []
        for acct in self.all_nums():
            for g in groups:
                if not self.is_used(acct, g):
                    continue
                lst = self.sched_list(acct, g)
                for ds in (prev, picked):
                    for rec in [r for r in lst if r['d'] == ds]:
                        s, e = session_for(rec, ds)
                        if e <= day_start or s >= day_end:
                            continue
                        rows.append({'acct': acct, 'grp': g, 'ck': rec.get('_ck') or ds, 'rec': rec, 'start': s, 'end': e,
                                     'carry': ds != picked,
                                     'status': 'wait' if now_ms < s else ('on' if now_ms < e else 'done'),
                                     'party': (rec.get('_pt') or {}).get('name') or ''})
        return rows


def js_str(v):
    """String(number) — 정수면 소수점 없이"""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def sched_dup_ck(lst):
    seen, dup = set(), False
    for r in lst:
        if r['d'] in seen:
            dup = True
            break
        seen.add(r['d'])
    if not dup:
        return lst
    order = sorted(lst, key=lambda x: str(x['in']))   # JS sort 는 안정 정렬 (localeCompare = 숫자 문자열은 같은 순서)
    cnt, ck = {}, {}
    for r in order:
        cnt[r['d']] = cnt.get(r['d'], 0) + 1
        if cnt[r['d']] > 1:
            ck[id(r)] = r['d'] + '~' + str(cnt[r['d']])
    return [dict(r, _ck=ck[id(r)]) if id(r) in ck else r for r in lst]


def pt_split(k):
    import re
    m = re.match(r'^(\d+)([AB])$', str(k))
    return (int(m.group(1)), m.group(2)) if m else (0, 'A')


def session_for(rec, base_date=None):
    if rec.get('_pt'):
        return rec['_pt']['s'], rec['_pt']['e']
    base = day_ms(base_date or rec['d'])
    in_m, out_m = hm(rec['in']), hm(rec['out'])
    s = base + in_m * PT_M
    crosses = rec.get('next') == 1 or out_m <= in_m
    e = base + out_m * PT_M + (DAY_MS if crosses else 0)
    return s, e


def pt_sess(rec):
    s, e = session_for(rec, rec['d'])
    return {'s': s, 'e': e, 'rec': rec}


def _fix2(x):
    """+(x).toFixed(2)"""
    from decimal import Decimal, ROUND_HALF_UP
    return float(Decimal(repr(x)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))


def pt_rec(s, e, g, extra=None):
    S, E = local_dt(s), local_dt(e)
    d = S.strftime('%Y-%m-%d')
    r = {'d': d, 'w': WD_JS[(S.weekday() + 1) % 7], 'in': S.strftime('%H:%M'), 'out': E.strftime('%H:%M'),
         'next': 1 if E.strftime('%Y-%m-%d') != d else 0, 'up': _fix2((e - s) / 3600000), 'grp': g}
    r.update(extra or {})
    return r


def pt_apply_keep(lst, kp, keep_at, g, P):
    KA = abs_ms(keep_at)
    if KA != KA or not isinstance(kp, list):
        return lst
    W = KA - 21 * DAY_MS
    kept = []
    for x in kp:
        s, e = abs_ms(x[0]), abs_ms(x[1])
        kept.append({'s': s, 'e': e, 'ck': str(x[2] if len(x) > 2 and x[2] else '')})
    kept = [x for x in kept if x['s'] < KA and x['e'] > x['s'] and x['s'] >= W]
    kept.sort(key=lambda x: x['s'])
    if not kept:
        return lst

    def sess(r):
        s, e = session_for(r, r['d'])
        return {'s': s, 'e': e, 'r': r}
    rest = sorted([x for x in map(sess, lst) if x['s'] < W or x['s'] >= KA], key=lambda x: x['s'])
    last = kept[-1]
    if last['e'] > KA:
        while rest:
            nx = next((x for x in rest if x['s'] >= KA), None)
            if nx is None or nx['s'] - PT_H > KA:
                break
            rest = [x for x in rest if x is not nx]
        nx = next((x for x in rest if x['s'] >= KA), None)
        if nx is not None and last['e'] > nx['s'] - PT_H:
            last['e'] = nx['s'] - PT_H
    used, out = set(x['ck'] for x in kept), []
    for x in kept:
        out.append(pt_rec(x['s'], x['e'], g, {'_pt': {'s': x['s'], 'e': x['e'], 'name': P.get('name'), 'id': P.get('id'), 'kept': 1},
                                              '_ck': x['ck'] or fmt_date(x['s']) + '~pt'}))
    import re
    for x in rest:
        ck = x['r'].get('_ck') or x['r']['d']
        if ck in used:
            b = re.sub(r'~\d+$', '', ck)
            n = 2
            while (b + '~%d' % n) in used:
                n += 1
            ck = b + '~%d' % n
            out.append(dict(x['r'], _ck=ck))
        else:
            out.append(x['r'])
        used.add(ck)
    out.sort(key=lambda r: r['d'] + ' ' + r['in'])
    return out


# ---------------------------------------------------------------- 불러오기 (관제탑 이주 파일 폴더)
def load_dir(folder):
    import csv, json, os

    def rows(name):
        with open(os.path.join(folder, name), encoding='utf-8-sig', newline='') as f:
            return list(csv.DictReader(f))
    data = {}
    for r in rows('t1_고정시간표.csv'):
        key = r['pc'] if r['grp'] == 'A' else r['pc'] + '_B'
        up = float(r['up_hours'])
        data.setdefault(key, []).append({'d': r['date'], 'w': r['weekday'], 'in': r['in'], 'out': r['out'],
                                         'next': int(r['next']), 'up': up, 'grp': r['grp']})
    use = {r['pc']: {'A_use': r['A_use'], 'B_use': r['B_use']} for r in rows('t1_사용체크.csv')}
    with open(os.path.join(folder, 't1_파티.json'), encoding='utf-8') as f:
        parties = json.load(f)
    with open(os.path.join(folder, 't1_기준.json'), encoding='utf-8') as f:
        settings = json.load(f)
    return data, use, parties, settings


# ================================================================ 시간표 짜기 (참고코드_시간표짜기.py 그대로)
# 다른 팀 시각: other_teams = [(시간표, 사용체크), ...]
import random as _random
import bisect as _bisect

WD_KO = ["월", "화", "수", "목", "금", "토", "일"]
_EPOCH = datetime(2000, 1, 1)


def _mins(dt):
    return int((dt - _EPOCH).total_seconds() // 60)


def _sess_se(r):
    s = datetime.strptime(r["d"] + " " + r["in"], "%Y-%m-%d %H:%M")
    e = datetime.strptime(r["d"] + " " + r["out"], "%Y-%m-%d %H:%M")
    if r.get("next") == 1 or e <= s:
        e += timedelta(days=1)
    return s, e


def _parse_sessions(sched, accounts=None):
    out = {}
    for k, lst in (sched or {}).items():
        a = str(k).split("_")[0]
        for r in lst or []:
            try:
                s = datetime.strptime(r["d"] + " " + r["in"], "%Y-%m-%d %H:%M")
                e = datetime.strptime(r["d"] + " " + r["out"], "%Y-%m-%d %H:%M")
            except Exception:
                continue
            if e <= s:
                e += timedelta(days=1)
            g = "B" if (str(k).endswith("_B") or r.get("grp") == "B") else "A"
            if accounts is not None and (accounts.get(a) or {}).get(g + "_use") == "미사용":
                continue
            out.setdefault(a, []).append((s, e, g))
    for a in out:
        out[a].sort()
    return out


def schedule_shape(sched, accounts=None):
    per = _parse_sessions(sched, accounts)
    lenA, lenB, gaps, gapsA = [], [], [], []
    for L in per.values():
        for i, (s, e, g) in enumerate(L):
            (lenB if g == "B" else lenA).append((e - s).total_seconds() / 60)
            if i:
                gp = (s - L[i - 1][1]).total_seconds() / 60
                if gp >= 0:
                    gaps.append(gp)
        As = [x for x in L if x[2] == "A"]
        for i in range(1, len(As)):
            gp = (As[i][0] - As[i - 1][1]).total_seconds() / 60
            if gp >= 0:
                gapsA.append(gp)
    return {"hasB": len(lenB) > 0, "lenA": lenA, "lenB": lenB, "gaps": gaps, "gapsA": gapsA}


def _sampler(vals, lo_def, hi_def, jitter=15):
    if len(vals) >= 5:
        lo, hi = min(vals), max(vals)
        return lambda: max(lo, min(hi, _random.choice(vals) + _random.uniform(-jitter, jitter)))
    return lambda: _random.uniform(lo_def, hi_def)


def _nearest(sorted_list, x):
    i = _bisect.bisect_left(sorted_list, x)
    best = 10 ** 9
    if i < len(sorted_list):
        best = min(best, abs(sorted_list[i] - x))
    if i > 0:
        best = min(best, abs(x - sorted_list[i - 1]))
    return best


def abs_settings(settings):
    cur = dict(ABS_DEF)
    cur.update(settings or {})
    return cur


def rest_rule(settings):
    st = abs_settings(settings)
    return {"rest": (float(st.get("restMin", 6)) * 60, float(st.get("restMax", 24)) * 60) if st.get("restOn") else None,
            "sw": (float(st.get("swMin", 15)), float(st.get("swMax", 60))) if st.get("swOn") else None}


def rule_gap(rule, relay, prev_end, g_last_end, shape_gap, min_gap=1):
    lo, hi, miss = float(max(1, min_gap)), float("inf"), False
    if relay and rule["sw"]:
        lo, hi = rule["sw"]
    last = prev_end if not relay else g_last_end
    if rule["rest"] and last is not None:
        base = (last - prev_end).total_seconds() / 60
        rlo, rhi = base + rule["rest"][0], base + rule["rest"][1]
        nlo, nhi = max(lo, rlo, 1), min(hi, rhi)
        if nlo <= nhi:
            lo, hi = nlo, nhi
        else:
            miss = True
            if not (relay and rule["sw"]):
                lo = max(rlo, lo)
                hi = max(rhi, lo)
    v = shape_gap
    if not (lo <= v <= hi):
        v = _random.uniform(lo, hi) if hi != float("inf") else max(lo, v)
    return v, miss


def rule_len(rule, relay, s, other_last_end, L, op_lo, op_hi, gap_lo, gap_hi):
    if not (relay and rule["rest"]) or other_last_end is None:
        return L
    g2lo, g2hi = rule["sw"] if rule["sw"] else (gap_lo, gap_hi)
    base = (other_last_end - s).total_seconds() / 60
    llo, lhi = max(op_lo, base + rule["rest"][0] - g2hi), min(op_hi, base + rule["rest"][1] - g2lo)
    if llo <= lhi and not (llo <= L <= lhi):
        return _random.uniform(llo, lhi)
    return L


def regen_continue(sched, acc, settings, mode, cut, days, now=None, other_teams=()):
    """② 이어서 새로 뽑기. sched 를 그 자리에서 바꾸고 (실행 전 사본, 결과 요약)을 돌려줌.
    other_teams: [(시간표, 사용체크), ...] 다른 팀 (없으면 빈 목록)"""
    import copy
    before = copy.deepcopy(sched)
    _op = abs_settings(settings)
    op_lo, op_hi, sp = int(_op["opMin"] * 60), int(_op["opMax"] * 60), max(1, int(_op.get("spMin", 4)))
    now = (now or kst_now()).replace(second=0, microsecond=0)
    floor = cut if mode == "at" else now
    horizon = floor + timedelta(days=days)

    def used(a, g):
        return (acc.get(a) or {}).get(g + "_use") != "미사용"

    per = {}
    for k, L in sched.items():
        if not isinstance(L, list):
            continue
        a, _, sfx = str(k).partition("_")
        if not a.isdigit():
            continue
        for r in L:
            g = sfx if sfx in ("A", "B") else ("B" if r.get("grp") == "B" else "A")
            try:
                s_, e_ = _sess_se(r)
            except Exception:
                continue
            per.setdefault(a, []).append((s_, e_, g, r, L))
    gap_relay, gap_single, lens = [], [], []
    for a, X in per.items():
        X = sorted([x for x in X if used(a, x[2])], key=lambda x: x[0])
        groups = set(x[2] for x in X)
        for i in range(1, len(X)):
            gp = (X[i][0] - X[i - 1][1]).total_seconds() / 60
            if gp < 0:
                continue
            (gap_relay if len(groups) == 2 else gap_single).append(gp)
        lens += [(x[1] - x[0]).total_seconds() / 60 for x in X]
    in_range = [v for v in lens if op_lo <= v <= op_hi]

    def gap_of(relay):
        pool = gap_relay if relay else gap_single
        if len(pool) >= 5:
            return max(min(pool), 5, _random.choice(pool) + _random.uniform(-15, 15))
        return _random.uniform(14, 180) if relay else _random.uniform(360, 2000)

    rule = rest_rule(settings)
    glo, ghi = (min(gap_relay), max(gap_relay)) if len(gap_relay) >= 5 else (14, 180)
    rest_miss = 0

    def len_of():
        if len(in_range) >= 5 and _random.random() < 0.5:
            v = _random.choice(in_range) + _random.uniform(-15, 15)
            if op_lo <= v <= op_hi:
                return v
        return _random.uniform(op_lo, op_hi)

    plan = {}
    for a, X in per.items():
        ug = sorted(set(x[2] for x in X if used(a, x[2])))
        if not ug:
            continue
        X = sorted([x for x in X if x[2] in ug], key=lambda x: x[0])
        keep = [x for x in X if x[0] < floor]
        if mode == "next":
            nxt = [x for x in X if x[0] >= floor]
            if nxt:
                keep.append(nxt[0])
        drop = [x for x in X if not any(x is y for y in keep)]
        plan[a] = (ug, keep, drop)
    taken = []
    for osched, oacc in other_teams:
        for L2 in _parse_sessions(osched, oacc).values():
            for s_, e_, g_ in L2:
                taken += [_mins(s_), _mins(e_)]
    other_cnt = len(taken)
    other_sorted = sorted(taken)
    for a, X in per.items():
        for x in X:
            if a in plan and any(x is y for y in plan[a][2]):
                continue
            if not used(a, x[2]):
                continue
            taken += [_mins(x[0]), _mins(x[1])]
    taken.sort()
    made, durs, dist_other, kept_n = 0, [], [], 0
    for a in sorted(plan, key=lambda x: int(x)):
        ug, keep, drop = plan[a]
        kept_n += len(keep)
        for x in drop:
            try:
                x[4].remove(x[3])
            except ValueError:
                pass
        relay = len(ug) == 2
        last = max(keep, key=lambda x: x[1]) if keep else None
        prev_end = last[1] if last else None
        g = (("B" if last[2] == "A" else "A") if relay else ug[0]) if last else ug[0]
        last_end = {gg: max([x[1] for x in keep if x[2] == gg] or [None], key=lambda v: v or datetime.min) for gg in ("A", "B")}
        while True:
            placed = None
            for G in (sp, max(1, sp - 1), max(1, sp - 2), 1, 0):
                for _ in range(200):
                    miss = False
                    if prev_end is None:
                        s_ = floor + timedelta(minutes=_random.uniform(10, 1440))
                    else:
                        gv_, miss = rule_gap(rule, relay, prev_end, last_end[g], gap_of(relay), max(5, glo) if relay else 1)
                        s_ = prev_end + timedelta(minutes=gv_)
                        if s_ < floor:
                            s_ = floor + timedelta(minutes=_random.uniform(5, 120))
                    s_ = s_.replace(second=0, microsecond=0)
                    L_ = rule_len(rule, relay, s_, last_end["B" if g == "A" else "A"], len_of(), op_lo, op_hi, glo, ghi)
                    e_ = s_ + timedelta(minutes=int(round(L_)))
                    if _nearest(taken, _mins(s_)) >= G and _nearest(taken, _mins(e_)) >= G:
                        placed = (s_, e_, miss)
                        break
                if placed:
                    break
            s_, e_, miss = placed
            if s_ >= horizon:
                break
            row = {"d": s_.strftime("%Y-%m-%d"), "w": WD_KO[s_.weekday()], "in": s_.strftime("%H:%M"),
                   "out": e_.strftime("%H:%M"), "next": 1 if e_.date() > s_.date() else 0,
                   "up": round((e_ - s_).total_seconds() / 3600.0, 2), "grp": g}
            if g == "B" and not any(r.get("grp") == "B" for r in sched.get(a, [])):
                sched.setdefault(a + "_B", []).append(row)
            elif g == "A" and isinstance(sched.get(a + "_A"), list):
                sched[a + "_A"].append(row)
            else:
                sched.setdefault(a, []).append(row)
            for m_ in (_mins(s_), _mins(e_)):
                _bisect.insort(taken, m_)
                if other_cnt:
                    dist_other.append(_nearest(other_sorted, m_))
            durs.append((e_ - s_).total_seconds() / 3600.0)
            made += 1
            prev_end = e_
            last_end[g] = e_
            rest_miss += 1 if miss else 0
            if relay:
                g = "B" if g == "A" else "A"
    for k in list(sched.keys()):
        if isinstance(sched[k], list):
            sched[k].sort(key=lambda r: (r.get("d", ""), r.get("in", "")))
    stats = {"numbers": len(plan), "kept": kept_n, "made": made,
             "relay": sum(1 for a in plan if len(plan[a][0]) == 2), "single": sum(1 for a in plan if len(plan[a][0]) == 1),
             "minH": round(min(durs), 1) if durs else None, "maxH": round(max(durs), 1) if durs else None,
             "avgH": round(sum(durs) / len(durs), 1) if durs else None,
             "minGapOther": min(dist_other) if dist_other else None, "op": [_op["opMin"], _op["opMax"]],
             "floor": floor.strftime("%Y-%m-%d %H:%M"), "until": horizon.strftime("%Y-%m-%d"), "restMiss": rest_miss,
             "rest": rule["rest"] is not None, "sw": rule["sw"] is not None}
    return before, stats


def kst_now():
    import time
    return datetime(1970, 1, 1) + timedelta(seconds=time.time(), hours=9)


def kst_now_ms():
    import time
    return int(time.time() * 1000)


def kst_today():
    return kst_now().strftime("%Y-%m-%d")


def sched_key_group(k, r):
    """시간표 키·기록 → (번호 문자열, 군)"""
    a, _, sfx = str(k).partition("_")
    g = sfx if sfx in ("A", "B") else ("B" if r.get("grp") == "B" else "A")
    return a, g


def generate_fresh(sched, acc, settings, start_date, days, with_b, n_accts, other_teams=()):
    """① 처음부터 새로 짜기 (참고코드 generate_schedule 그대로, 단 AM에서는 사용 체크가 꺼진 번호·군은 빼고 짬 — 사용자 요청).
    - 미사용 번호·군의 지금 세션은 그대로 둔다 (지우지도 새로 짜지도 않음, 간격 계산에서도 뺌).
    - 사용 중인 번호(1~n_accts)는 지금 시간표를 버리고 새로 짠다. B군 포함이면 A·B 둘 다 쓰는 번호는 번갈아, 한 군만 쓰면 그 군만.
    - 모양(세션 길이·간격)은 이 팀의 지금 시간표(사용 중인 것)에서 가져온다 (원본: 첫 팀 시간표).
    새 시간표와 요약을 돌려준다 (sched 는 바꾸지 않음)."""
    def used(a, g):
        return (acc.get(str(a)) or {}).get(g + "_use") != "미사용"

    shape = schedule_shape(sched, acc)
    _op = abs_settings(settings)
    op_lo, op_hi = int(_op["opMin"] * 60), int(_op["opMax"] * 60)
    lenA = _sampler(shape["lenA"], op_lo, op_hi)
    lenB = _sampler(shape["lenB"] or shape["lenA"], op_lo, op_hi)
    gap_relay = _sampler(shape["gaps"] if shape["hasB"] else [], 14, 180)
    gap_single = _sampler(shape["gapsA"], 360, 2000)
    rule = rest_rule(settings)
    rgaps = shape["gaps"] if (with_b and shape["hasB"] and len(shape["gaps"]) >= 5) else []
    glo, ghi = (min(rgaps), max(rgaps)) if rgaps else (14, 180)
    rest_miss = 0

    other = []
    for osched, oacc in other_teams:
        for L in _parse_sessions(osched, oacc).values():
            for s, e, g in L:
                other += [_mins(s), _mins(e)]
    other.sort()
    taken = list(other)

    out = {}
    for k, L in sched.items():          # 미사용 번호·군은 그대로 둠
        if not isinstance(L, list):
            continue
        keep = [r for r in L if not used(*sched_key_group(k, r))]
        if keep:
            out[k] = list(keep)

    day0 = datetime.strptime(start_date, "%Y-%m-%d")
    end_limit = day0 + timedelta(days=days)
    dist_other, durs, nums = [], [], 0
    order = list(range(1, n_accts + 1))
    _random.shuffle(order)
    for a in order:
        groups = [g for g in (("A", "B") if with_b else ("A",)) if used(a, g)]
        if not groups:
            continue
        nums += 1
        relay = len(groups) == 2
        g = _random.choice(groups)
        gap = gap_relay if relay else gap_single
        prev_end = None
        last_end = {"A": None, "B": None}
        while True:
            placed = None
            for G in (5, 4, 3, 2, 1, 0):
                for _ in range(200):
                    miss = False
                    if prev_end is None:
                        s = day0 + timedelta(minutes=_random.uniform(0, 1440))
                    else:
                        gv_, miss = rule_gap(rule, relay, prev_end, last_end[g], gap(), glo if relay else 1)
                        s = prev_end + timedelta(minutes=gv_)
                    s = s.replace(second=0, microsecond=0)
                    L = int(round(lenA() if g == "A" else lenB()))
                    if not (op_lo <= L <= op_hi):
                        L = int(round(_random.uniform(op_lo, op_hi)))
                    L = int(round(rule_len(rule, relay, s, last_end["B" if g == "A" else "A"], L, op_lo, op_hi, glo, ghi)))
                    e = s + timedelta(minutes=L)
                    if _nearest(taken, _mins(s)) >= G and _nearest(taken, _mins(e)) >= G:
                        placed = (s, e, L, miss)
                        break
                if placed:
                    break
            s, e, L, miss = placed
            if s >= end_limit:
                break
            key = str(a) if g == "A" else "%d_B" % a
            out.setdefault(key, []).append({
                "d": s.strftime("%Y-%m-%d"), "w": WD_KO[s.weekday()],
                "in": s.strftime("%H:%M"), "out": e.strftime("%H:%M"),
                "next": 1 if e.date() > s.date() else 0,
                "up": round(L / 60.0, 2), "grp": g})
            for m in (_mins(s), _mins(e)):
                if other:
                    dist_other.append(_nearest(other, m))
                _bisect.insort(taken, m)
            durs.append(L / 60.0)
            prev_end = e
            last_end[g] = e
            rest_miss += 1 if miss else 0
            if relay:
                g = "B" if g == "A" else "A"
    for k in out:
        out[k].sort(key=lambda r: (r.get("d", ""), r.get("in", "")))

    def knum(k):
        a, _, sfx = k.partition("_")
        return (int(a) if a.isdigit() else 10 ** 9, sfx)
    ordered = {k: out[k] for k in sorted(out, key=knum)}
    stats = {"numbers": nums, "made": len(durs),
             "minH": round(min(durs), 1) if durs else None, "maxH": round(max(durs), 1) if durs else None,
             "avgH": round(sum(durs) / len(durs), 1) if durs else None,
             "minGapOther": min(dist_other) if dist_other else None, "restMiss": rest_miss,
             "op": [_op["opMin"], _op["opMax"]], "from": start_date, "until": end_limit.strftime("%Y-%m-%d"),
             "withB": bool(with_b), "rest": rule["rest"] is not None, "sw": rule["sw"] is not None}
    return ordered, stats
