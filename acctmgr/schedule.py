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
           "opMin": 10, "opMax": 18, "restOn": 0, "restMin": 6, "restMax": 24, "swOn": 0, "swMin": 15, "swMax": 60,
           # v7.2~7.4 시간표 짜기: 번호마다 성향 / 겹침 남기기 / 가끔 변칙
           "traitOn": 0, "traitSeed": 1, "ovOn": 0, "ovPct": 8, "irOn": 0, "irPct": 10}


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
                # v7.4 보완: 기준 계정이 가동 기준보다 짧게 켠 세션(가끔 변칙·나눠 켜기)은 따라가는 계정도 같이 짧게
                b_len = b['e'] - b['s']
                short_b = b_len < op_min
                dur_lo = max(PT_H, b_len - 2 * off_hi) if short_b else op_min
                dur_hi = min(op_max, b_len + 2 * off_hi) if short_b else op_max
                need = max(0, b_len - 2 * off_hi) if short_b else N
                gap_min = PT_H / 2 if short_b else PT_H     # 나눠 켜기 사이(1.5시간~)도 따라갈 수 있게
                combos = [[pS, pE], [-1, 1], [pS, -pE], [-pS, pE], [1, -1]]
                pick, best_score = None, float('-inf')
                for sS, sE in combos:
                    s = pick_off(b['s'], sS, rS)
                    e = pick_off(b['e'], sE, rE)
                    if s < prev_e + gap_min:
                        continue
                    du = e - s
                    ov = min(e, b['e']) - max(s, b['s'])
                    dur_ok = dur_lo <= du <= dur_hi
                    if dur_ok and ov >= need:
                        pick = (s, e)
                        break
                    score = (1e12 if dur_ok else 0) + ov
                    if score > best_score:
                        best_score, pick = score, (s, e)
                if pick is None:      # v7.4 보완: 딱 1시간 쉬기 없앰
                    s0 = prev_e + gap_min + rand_int(r, 0, 90) * PT_M
                    pick = (s0, max(s0 + dur_lo, b['e'] + off_lo))
                s, e = pick

                # 가동 시간 기준은 꼭 지킴 — v7.4 보완: 딱 경계로 자르지 않고 범위 안쪽으로 몇 분~30분 랜덤
                def slack():
                    return rand_int(r, 1, max(1, min(30, js_round((dur_hi - dur_lo) / PT_M / 3)))) * PT_M
                if e - s > dur_hi:
                    e = s + dur_hi - slack()
                if e - s < dur_lo:
                    e = s + dur_lo + slack()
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

    @staticmethod
    def followers_of(P):
        mem = list(P.get('members') or [])
        return [x for x in mem if x != P.get('leader')] if P.get('basis') == 'leader' else mem

    def _ev_of(self, act):
        """v7.4 보완: 따라가는 계정이 피해야 할 동작 = 파티를 따라가는 계정이 아닌 사용 중인 계정의 원본 시각 (다른 파티 기준 계정 포함)"""
        follow_set = set(k for p in act for k in self.followers_of(p))
        ev_of = {}
        for a in self.all_nums():
            for g in ('A', 'B'):
                k = '%d%s' % (a, g)
                if k in follow_set or not self.is_used(a, g):
                    continue
                ev_of[k] = []
                for r in self.pt_raw(k):
                    x = pt_sess(r)
                    ev_of[k].extend([x['s'], x['e']])
        return ev_of

    def _others_iter(self, act):
        """파티를 목록 순서대로: (파티, 피할 시각 = 앞에서 정한 다른 파티 따라가는 계정 + 이 파티 밖 계정, 계산 결과)"""
        ev_of, placed_f = self._ev_of(act), []
        for P in act:
            mem = P.get('members') or []
            others = list(placed_f)
            for k in ev_of:
                if k not in mem:
                    others.extend(ev_of[k])
            C = self.pt_compute(P, others)
            for k in C['followers']:
                for x in C['out'][k]:
                    placed_f.extend([x['s'], x['e']])
            yield P, others, C

    def others_for(self, P, act):
        """미리보기용: 파티 P 를 계산할 때 피할 시각 (act 안에서 P 앞 파티까지 반영)"""
        for Q, others, _C in self._others_iter(act):
            if Q is P:
                return others
        return []

    def pt_build(self):
        res = {}
        act = self.active_parties()
        if not act:
            return res
        for P, _others, C in self._others_iter(act):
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


def rule_gap(rule, relay, prev_end, g_last_end, shape_gap, min_gap=1, tr_gap=None, pers=None):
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
    if pers is not None and not rule["rest"] and not relay:     # v7.4 휴식 기준 꺼짐: 이 번호만의 휴식 습관
        for _ in range(30):                                     # v7.6 한 번 휴식 최소 8시간: 모자라면 다시 뽑음
            v = min(PERS_MAX, pers[0] * _random.lognormvariate(0.0, pers[1]))
            if v >= PERS_MIN:
                break
        else:
            v = PERS_MIN + _random.uniform(0, 90)
        return max(lo, v), miss
    v = shape_gap
    if tr_gap is not None:                  # v7.2 번호마다 성향
        v = trait_pick(lo, hi, tr_gap) if hi != float("inf") else max(lo, v * (0.8 + 0.4 * tr_gap[0]))
    elif not (lo <= v <= hi):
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


# ---------------------------------------------------------------- v7.2~7.7 번호마다 성향 · 휴식 습관 · 가끔 변칙 · 겹침 남기기
OV_LO = 1                  # 일부러 남기는 겹침도 다른 동작과 1분 이상
OV_PAIR_MIN = 7 * 1440     # 같은 두 번호 겹침 사이 최소 (분)
PERS_REST = (480, 1200)    # 휴식 습관 가운데 범위 (분, 8~20시간)
PERS_MIN = 480             # 한 번 휴식 최소 8시간 (나눠 켜기 사이는 예외)
PERS_SIG = (0.2, 0.55)     # 흔들림 (로그 정규 σ)
PERS_MAX = 2160            # 한 번 휴식 최대 36시간
PERS_AVOID = 60            # 가동+휴식 평균이 24시간 ±1시간이면 밖으로 옮김
IR_KINDS = (("short", 0.40), ("skip", 0.35), ("split", 0.25))
IR_SHORT = (240, 480)      # 짧게만 켜기: 4~8시간
IR_SKIP1 = (1080, 1800)    # 하루 쉬기(한 군만 쓰는 번호): 휴식 18~30시간
IR_SKIP2 = (180, 480)      # 하루 쉬기(A·B 번갈아 쓰는 번호): 3~8시간 비움
IR_SPLIT = (0.3, 0.6)      # 나눠 켜기: 앞 30~60% / 나머지
IR_BREAK = (90, 240)       # 나눠 켜기 사이 1.5~4시간
IR_NAMES = {"short": "짧게만 켜기", "skip": "하루 쉬기", "split": "나눠 켜기"}


def trait_of(tid, a, seed):
    r = _random.Random("%s|%s|%s" % (tid, a, seed))
    tr = {"len": (r.uniform(0.2, 0.8), r.uniform(0.5, 0.8)), "gap": (r.uniform(0.2, 0.8), r.uniform(0.5, 0.8))}
    tr["rest"] = (PERS_REST[0] * (PERS_REST[1] / PERS_REST[0]) ** r.random(), r.uniform(*PERS_SIG))
    w = [r.uniform(0.2, 1.0) for _ in IR_KINDS]
    tr["ir"] = (r.uniform(0.2, 1.8), tuple(x / sum(w) for x in w))
    return tr


def pers_mean(rc, sg):
    """휴식 습관 (가운데 rc, 흔들림 sg) 을 최소 8시간 밑은 다시 뽑을 때의 평균 (분)"""
    cdf = lambda x: 0.5 * (1 + math.erf(x / math.sqrt(2)))
    z0 = math.log(PERS_MIN / rc) / sg
    p = 1 - cdf(z0)
    if p < 0.03:
        return PERS_MIN + 45.0
    return rc * math.exp(sg * sg / 2) * (1 - cdf(z0 - sg)) / p


def pers_fix(tr, op_lo, op_hi):
    lm = op_lo + min(0.75, max(0.25, tr["len"][0])) * (op_hi - op_lo)
    rc, sg = tr["rest"]
    cyc = lm + pers_mean(rc, sg)
    if abs(cyc - 1440) >= PERS_AVOID:
        return tr
    for step in range(1, 200):
        for d in ((1, -1) if cyc >= 1440 else (-1, 1)):
            r2 = rc + d * 5 * step
            if r2 >= PERS_MIN and abs(lm + pers_mean(r2, sg) - 1440) >= PERS_AVOID:
                return dict(tr, rest=(float(r2), sg))
    return tr


def trait_fix(tr, op_lo, op_hi, rule):
    if not rule.get("rest"):
        return tr
    (lc, lw), (gc, gw) = tr["len"], tr["gap"]
    rlo, rhi = rule["rest"]
    R = rhi - rlo
    if R <= 0:
        return tr
    base = op_lo + lc * (op_hi - op_lo) + rlo
    if abs(base + gc * R - 1440) >= 30:
        return tr
    cands = [(t - base) / R for t in (1410, 1470)]
    cands = [c for c in cands if 0.25 <= c <= 0.75]
    if not cands:
        return tr
    return dict(tr, gap=(min(cands, key=lambda c: abs(c - gc)), gw))     # v7.7: rest·ir 도 그대로 남김


def trait_pick(lo, hi, tc):
    c = min(0.75, max(0.25, tc[0]))
    u = _random.betavariate(5.0 * c, 5.0 * (1.0 - c))
    return lo + u * (hi - lo)


def ir_roll(pct, ws=None):
    if _random.random() >= max(0.0, min(0.5, pct / 100.0)):
        return None
    r, acc = _random.random(), 0.0
    for i, (k, w) in enumerate(IR_KINDS):
        acc += ws[i] if ws else w
        if r < acc:
            return k
    return "short"


def trait_word(c):
    return "짧은 편" if c < 0.4 else ("긴 편" if c > 0.6 else "보통")


def team_traits(tid, settings, a_list, single=None):
    """번호별 성향 (켜져 있을 때만) → {번호: 성향}. single: 한 군만 쓰는 번호 모음"""
    st = abs_settings(settings)
    if not st.get("traitOn"):
        return {}
    op_lo, op_hi = int(st["opMin"] * 60), int(st["opMax"] * 60)
    rule = rest_rule(settings)
    out = {}
    for a in a_list:
        tr = trait_of(tid, str(a), st.get("traitSeed", 1))
        if single is None or str(a) in single:
            tr = trait_fix(tr, op_lo, op_hi, rule)
            if not rule.get("rest"):
                tr = pers_fix(tr, op_lo, op_hi)
        out[str(a)] = tr
    return out


def traits_preview(tid, sched, acc, settings):
    """번호별 성향 보기: [{a, len(시간), lenW, gap(시간)|None, gapW, ir(%)|None}]"""
    st = abs_settings(settings)
    if not st.get("traitOn"):
        return []
    per = _parse_sessions(sched, acc)
    nums = sorted(per, key=lambda x: int(x) if str(x).isdigit() else 10 ** 6)
    single = set(a for a in nums if len(set(x[2] for x in per[a])) == 1)
    tr_all = team_traits(tid, settings, nums, single)
    op_lo, op_hi = st["opMin"] * 60, st["opMax"] * 60
    rule = rest_rule(settings)
    out = []
    for a in nums:
        tr = tr_all.get(str(a))
        if not tr:
            continue
        avg = lambda lo, hi, tc: round((lo + min(0.75, max(0.25, tc[0])) * (hi - lo)) / 60, 1)
        gap = avg(rule["rest"][0], rule["rest"][1], tr["gap"]) if (rule["rest"] and a in single) else None
        gapW = trait_word(tr["gap"][0])
        if not rule["rest"] and a in single:
            gap = round(tr["rest"][0] / 60, 1)
            gapW = "짧은 편" if gap < 10.5 else ("긴 편" if gap > 15 else "보통")
        out.append({"a": str(a), "len": avg(op_lo, op_hi, tr["len"]), "lenW": trait_word(tr["len"][0]),
                    "gap": gap, "gapW": gapW,
                    "ir": round(float(st.get("irPct", 10)) * tr["ir"][0]) if st.get("irOn") else None})
    return out


def _near_list(taken, m, within):
    i = _bisect.bisect_left(taken, m)
    out = []
    j = i - 1
    while j >= 0 and m - taken[j] < within:
        out.append(taken[j])
        j -= 1
    j = i
    while j < len(taken) and taken[j] - m < within:
        out.append(taken[j])
        j += 1
    return out


def ov_ok(taken, owner, pair_last, a, m, wall, want=True):
    if _nearest(taken, m) < OV_LO:
        return False
    near = _near_list(taken, m, wall)
    if want and not any(o != a for x in near for o in owner.get(x, ())):
        return False
    for x in _near_list(taken, m, max(wall, 10)):
        for o in owner.get(x, ()):
            if o == a:
                continue
            p = (min(a, o, key=int), max(a, o, key=int))
            if p in pair_last and abs(m - pair_last[p]) < OV_PAIR_MIN:
                return False
    return True


def ov_mark(taken, owner, pair_last, a, m, wall):
    hit = False
    for x in _near_list(taken, m, max(wall, 10)):
        for o in owner.get(x, ()):
            if o != a:
                pair_last[(min(a, o, key=int), max(a, o, key=int))] = m
                hit = hit or abs(x - m) < wall
    return hit


def ov_roll(pct):
    r = _random.random()
    p = max(0.0, min(0.3, pct / 100.0))
    return "s" if r < p else ("e" if r < 2 * p else None)


def regen_continue(sched, acc, settings, mode, cut, days, now=None, other_teams=(), tid="t1"):
    """② 이어서 새로 뽑기 (참고코드 v7.7 regen_continue 그대로). sched 를 그 자리에서 바꾸고 (실행 전 사본, 결과 요약)을 돌려줌.
    other_teams: [(시간표, 사용체크), ...] 다른 팀 (없으면 빈 목록). tid: 성향 뽑기용 팀 이름 (관제탑과 같게 't1')"""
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
    owner, pair_last, ov_made = {}, {}, 0          # v7.2 겹침: 이 팀 동작의 번호
    for a, X in per.items():
        for x in X:
            if a in plan and any(x is y for y in plan[a][2]):
                continue
            if not used(a, x[2]):
                continue
            taken += [_mins(x[0]), _mins(x[1])]
            owner.setdefault(_mins(x[0]), []).append(a)
            owner.setdefault(_mins(x[1]), []).append(a)
    taken.sort()
    traits = team_traits(tid, settings, list(plan), set(a for a in plan if len(plan[a][0]) == 1))   # v7.2 번호마다 성향
    ov_on, ov_pct = bool(_op.get("ovOn")), float(_op.get("ovPct", 8))
    ir_on, ir_pct = bool(_op.get("irOn")), float(_op.get("irPct", 10))
    ir_cnt = {"short": 0, "skip": 0, "split": 0}
    made, durs, dist_other, kept_n = 0, [], [], 0
    for a in sorted(plan, key=lambda x: int(x)):
        ug, keep, drop = plan[a]
        tr = traits.get(a)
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
        pend = None                            # v7.3 나눠 켜기 뒷부분 남은 길이(분)
        while True:
            placed = None
            ovw = ov_roll(ov_pct) if ov_on else None
            ir = ir_roll(ir_pct * (tr["ir"][0] if tr else 1), tr["ir"][1] if tr else None) if (ir_on and prev_end is not None and pend is None) else None
            if ir == "split" and relay:
                ir = "short"
            for G in (sp, max(1, sp - 1), max(1, sp - 2), 1, 0):
                for _ in range(200):
                    miss = False
                    if prev_end is None:
                        s_ = floor + timedelta(minutes=_random.uniform(10, 1440))
                    else:
                        if pend is not None:
                            s_ = prev_end + timedelta(minutes=_random.uniform(*IR_BREAK))
                        elif ir == "skip":
                            s_ = prev_end + timedelta(minutes=_random.uniform(*(IR_SKIP2 if relay else IR_SKIP1)))
                        else:
                            gv_, miss = rule_gap(rule, relay, prev_end, last_end[g], gap_of(relay), max(5, glo) if relay else 1,
                                                 tr["gap"] if tr else None, tr["rest"] if tr else None)
                            s_ = prev_end + timedelta(minutes=gv_)
                        if s_ < floor:
                            s_ = floor + timedelta(minutes=_random.uniform(5, 120))
                    s_ = s_.replace(second=0, microsecond=0)
                    total = None
                    if pend is not None:
                        L_ = pend
                    elif ir == "short":
                        L_ = _random.uniform(*IR_SHORT)
                    else:
                        L_ = rule_len(rule, relay, s_, last_end["B" if g == "A" else "A"],
                                      trait_pick(op_lo, op_hi, tr["len"]) if tr else len_of(), op_lo, op_hi, glo, ghi)
                        if ir == "split":
                            total, L_ = L_, L_ * _random.uniform(*IR_SPLIT)
                    e_ = s_ + timedelta(minutes=int(round(L_)))
                    okS = ov_ok(taken, owner, pair_last, a, _mins(s_), sp, G == sp) if (ovw == "s" and G) else _nearest(taken, _mins(s_)) >= G
                    okE = ov_ok(taken, owner, pair_last, a, _mins(e_), sp, G == sp) if (ovw == "e" and G) else _nearest(taken, _mins(e_)) >= G
                    if okS and okE:
                        placed = (s_, e_, miss, total)
                        break
                if placed:
                    break
            s_, e_, miss, total = placed
            if s_ >= horizon:
                break
            pend = (total - (e_ - s_).total_seconds() / 60) if total else None
            if ir:
                ir_cnt[ir] += 1
            if ovw:
                ov_made += 1 if ov_mark(taken, owner, pair_last, a, _mins(s_) if ovw == "s" else _mins(e_), sp) else 0
            owner.setdefault(_mins(s_), []).append(a)
            owner.setdefault(_mins(e_), []).append(a)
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
             "rest": rule["rest"] is not None, "sw": rule["sw"] is not None,
             "trait": bool(traits), "ov": ov_made if ov_on else None, "sp": sp,
             "ir": ir_cnt if ir_on else None}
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


def generate_fresh(sched, acc, settings, start_date, days, with_b, n_accts, other_teams=(), tid="t1"):
    """① 처음부터 새로 짜기 (참고코드 v7.7 generate_schedule 그대로, 단 AM에서는 사용 체크가 꺼진 번호·군은 빼고 짬 — 사용자 요청).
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
    traits = team_traits(tid, settings, order, None if with_b else set(str(x) for x in order))   # v7.2 번호마다 성향
    ov_on, ov_pct, WALL = bool(_op.get("ovOn")), float(_op.get("ovPct", 8)), 5                  # 겹침 (새로 짜기 최소 간격 = 5분)
    owner, pair_last, ov_made = {}, {}, 0
    ir_on, ir_pct = bool(_op.get("irOn")), float(_op.get("irPct", 10))
    ir_cnt = {"short": 0, "skip": 0, "split": 0}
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
        tr = traits.get(str(a))
        pend = None
        while True:
            placed = None
            ovw = ov_roll(ov_pct) if ov_on else None
            ir = ir_roll(ir_pct * (tr["ir"][0] if tr else 1), tr["ir"][1] if tr else None) if (ir_on and prev_end is not None and pend is None) else None
            if ir == "split" and relay:
                ir = "short"
            for G in (5, 4, 3, 2, 1, 0):
                for _ in range(200):
                    miss = False
                    if prev_end is None:
                        s = day0 + timedelta(minutes=_random.uniform(0, 1440))
                    elif pend is not None:
                        s = prev_end + timedelta(minutes=_random.uniform(*IR_BREAK))
                    elif ir == "skip":
                        s = prev_end + timedelta(minutes=_random.uniform(*(IR_SKIP2 if relay else IR_SKIP1)))
                    else:
                        gv_, miss = rule_gap(rule, relay, prev_end, last_end[g], gap(), glo if relay else 1,
                                             tr["gap"] if tr else None, tr["rest"] if tr else None)
                        s = prev_end + timedelta(minutes=gv_)
                    s = s.replace(second=0, microsecond=0)
                    L = int(round(lenA() if g == "A" else lenB()))
                    if not (op_lo <= L <= op_hi):
                        L = int(round(_random.uniform(op_lo, op_hi)))
                    if tr:
                        L = int(round(trait_pick(op_lo, op_hi, tr["len"])))
                    total = None
                    if pend is not None:
                        L = int(round(pend))
                    elif ir == "short":
                        L = int(round(_random.uniform(*IR_SHORT)))
                    else:
                        L = int(round(rule_len(rule, relay, s, last_end["B" if g == "A" else "A"], L, op_lo, op_hi, glo, ghi)))
                        if ir == "split":
                            total, L = L, int(round(L * _random.uniform(*IR_SPLIT)))
                    e = s + timedelta(minutes=L)
                    ms, me = _mins(s), _mins(e)
                    okS = ov_ok(taken, owner, pair_last, str(a), ms, WALL, G == 5) if (ovw == "s" and G) else _nearest(taken, ms) >= G
                    okE = ov_ok(taken, owner, pair_last, str(a), me, WALL, G == 5) if (ovw == "e" and G) else _nearest(taken, me) >= G
                    if okS and okE:
                        placed = (s, e, L, miss, total)
                        break
                if placed:
                    break
            s, e, L, miss, total = placed
            if s >= end_limit:
                break
            pend = (total - L) if total else None
            if ir:
                ir_cnt[ir] += 1
            if ovw:
                ov_made += 1 if ov_mark(taken, owner, pair_last, str(a), _mins(s) if ovw == "s" else _mins(e), WALL) else 0
            owner.setdefault(_mins(s), []).append(str(a))
            owner.setdefault(_mins(e), []).append(str(a))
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
             "withB": bool(with_b), "rest": rule["rest"] is not None, "sw": rule["sw"] is not None,
             "trait": bool(traits), "ov": ov_made if ov_on else None, "sp": 5,
             "ir": ir_cnt if ir_on else None}
    return ordered, stats
