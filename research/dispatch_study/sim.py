"""Flood-rescue dispatch simulation. Same 10 s decision loop, score and move rule as Trident (triage.py, sos.py)."""

import json
import sys
from pathlib import Path
import numpy as np
from numba import njit, prange

TICK = 10.0 / 60  # minutes
W_NONE, W_HELD = 0.2, 0.2
RULES = {  # wearable (0 none, 1 live, 2 held, 3 perfect), order (0 FCFS, 1 nearest, 2 score, 3 alarm then nearest,
    # 4 distance and urgency: smallest driving minutes minus w x score), move (0 no, 1 any, 2 gate),
    # 5 highest waiting priority class, then nearest), min score, min risk, hold s, donor min priority[, w[, b]]
    # b: minutes of driving that a critical alarm is worth (instead of its 30 score points); only with order 4
    'R1': (0, 0, 0, 0, 0, 0, 0),
    'R2': (0, 1, 0, 0, 0, 0, 0),
    'R3': (0, 2, 0, 0, 0, 0, 0),
    'R4': (1, 2, 0, 0, 0, 0, 0),
    'R5': (2, 2, 0, 0, 0, 0, 0),
    'R6': (2, 2, 1, 0, 0, 0, 0),
    'R7': (1, 2, 2, 80, 0.85, 60, 4),
    'R8': (2, 2, 2, 80, 0.85, 60, 4),
    'R9': (2, 2, 2, 60, 0.75, 60, 3),
    'R10': (3, 2, 2, 60, 0.75, 60, 3),
    'R11': (2, 3, 0, 0, 0, 0, 0),
    'R12': (1, 3, 0, 0, 0, 0, 0),  # added after the pilot: alarms first, else nearest
    # added after the internal review; w (minutes of driving per score point) tuned on pilot seeds only (tune_w.py)
    'R13': (0, 4, 0, 0, 0, 0, 0, W_NONE),
    'R14': (2, 4, 0, 0, 0, 0, 0, W_HELD),
    'R15': (1, 4, 0, 0, 0, 0, 0, W_HELD),
    # added after the second review: strict priority class, then the nearest request within the class (usual ambulance practice)
    'R16': (0, 5, 0, 0, 0, 0, 0),
    'R17': (2, 5, 0, 0, 0, 0, 0),
}
BONUS = [0.0, 3.0, 6.0, 10.0, 15.0, 20.0, 30.0, 45.0, 60.0]
CEILING = {f'{n}{b:.0f}': (m, 4, 0, 0, 0, 0, 0, W_HELD, b) for n, m in (('held', 2), ('perfect', 3)) for b in BONUS} | {
    'R13': RULES['R13'],
    'R16': RULES['R16'],
}
BASE = dict(
    per_h=12.5,
    hours=24,
    teams=12,
    crit=0.10,
    crit_now=0.5,
    onset_mean=60.0,
    wear=0.30,
    catch_fall=0.615,
    catch_other=0.70,
    fa_8h=0.735,
    fa_mult=1.0,
    severe_true=0.828,
    severe_false=0.889,
    fall_s=121.5,
    setout=5.0,
    scene=22.12,
    handover=15.05,
    shape=4.0,
    inj_crit=0.6,
    inj_other=0.1,
    button=0.0,
    mix=(0.4, 0.3, 0.3),
    roads='mid',
    sites='flooded',
    lag=0.0,
    peak=0.0,
    plan='true',
    noise=0.0,
)  # lag: mean minutes from the emergency to the call, if critical when calling
# peak: share of requests moved into hours 9-15; plan: travel times the dispatcher sees; noise: their log sd
NA = 9  # alarm slots: 1 true + 8 false


def victims(p, rng):
    n = rng.poisson(p['per_h'] * p['hours'])
    t = np.sort(rng.uniform(0, p['hours'] * 60, n))
    if p.get('peak', 0) > 0:  # same total demand, part of it squeezed into six hours
        g = np.linspace(0, p['hours'] * 60, 1441)
        f = (1 - p['peak']) * g / g[-1] + p['peak'] * np.clip((g - 540) / 360, 0, 1)
        t = np.interp(t / g[-1], f, g)
    crit = rng.random(n) < p['crit']
    now = rng.random(n) < p['crit_now']
    onset = np.where(crit, t + np.where(now, 0, rng.exponential(p['onset_mean'], n)), np.inf)
    # what the caller reports (points of triage.py, without wearable and waiting)
    u = rng.random((n, 12))
    inj = u[:, 0] < np.where(crit & now, p['inj_crit'], p['inj_other'])
    people = 1 + rng.poisson(2.0, n)
    pts = np.full(n, 15) + 10 * inj + np.minimum(10, 2 * (people - 1))
    for k, (q, w) in enumerate([(0.10, 12), (0.03, 8), (0.15, 6), (0.25, 6), (0.05, 8)]):
        pts += w * (u[:, 1 + k] < q)
    sup = np.array([10, 7, 2, 0])
    cut = np.array([0.1, 0.3, 0.6])
    pts += sup[np.searchsorted(cut, u[:, 6])] + sup[np.searchsorted(cut, u[:, 7])] // 2 + 4 * (u[:, 8] < 0.15)
    wear = u[:, 9] < p['wear']
    btn = np.where(wear & (u[:, 10] < p['button']), 40, 0)
    kind = np.searchsorted(np.cumsum(p['mix'])[:2], rng.random(n))  # 0 fall, 1 acute, 2 slow
    v = rng.random((n, 3))
    a0, a1, ar = np.full((n, NA), np.inf), np.full((n, NA), -np.inf), np.zeros((n, NA))
    ok = wear & crit & (v[:, 0] < np.where(kind == 0, p['catch_fall'], p['catch_other']))
    a0[:, 0] = np.where(ok, onset + np.choose(kind, [33 / 60, 75 / 60, 5.0]), np.inf)
    a1[:, 0] = np.where(kind == 0, a0[:, 0] + p['fall_s'] / 60, np.inf)
    a1[~ok, 0] = -np.inf
    ar[:, 0] = np.choose(
        kind, [np.where(v[:, 1] < p['severe_true'], 0.9, 0.8), 0.85, np.where(v[:, 2] < 0.5, 0.75, 0.6)]
    )
    rate = p['fa_8h'] * p['fa_mult'] / 480
    gaps, sev = rng.exponential(1.0, (n, NA - 1)), rng.random((n, NA - 1))
    if rate > 0:
        s = t[:, None] + np.cumsum(gaps, 1) / rate
        a0[:, 1:] = np.where(wear[:, None], s, np.inf)
        a1[:, 1:] = np.where(wear[:, None], s + p['fall_s'] / 60, -np.inf)
        ar[:, 1:] = np.where(sev < p['severe_false'], 0.9, 0.8)
    g = lambda m: rng.gamma(p['shape'], m / p['shape'], n) if m > 0 else np.zeros(n)
    d = dict(
        t=t,
        crit=crit,
        onset=onset,
        pts=pts,
        btn=btn,
        wear=wear,
        a0=a0,
        a1=a1,
        ar=ar,
        scene=g(p['scene']),
        hand=g(p['handover']),
        usite=rng.random(n),
    )
    if p.get('lag', 0) > 0:  # emergency before the call; alarms of the last hour stay on the record
        back = np.where(crit & now, rng.exponential(p['lag'], n), 0.0)
        d['onset'] = onset - back
        a0[:, 0] -= back
        a1[:, 0] -= back
        a0[:, 1:] -= 60
        a1[:, 1:] -= 60
    return d


@njit(cache=True)
def flag(i, t, mode, a0, a1, ar, wear, onset):
    """(critical alarm shown, risk, minutes it has been shown)"""
    if mode == 0 or not wear[i]:
        return False, 0.0, 0.0
    if mode == 3:
        return (t >= onset[i]), 0.95, t - onset[i]
    on, risk, since = False, 0.0, t
    for k in range(a0.shape[1]):
        if a0[i, k] <= t and (mode == 2 or t < a1[i, k]):
            on = True
            risk = max(risk, ar[i, k])
            since = min(since, a0[i, k])
    return on, risk, t - since


@njit(cache=True)
def run(
    mode,
    order,
    move,
    smin,
    rmin,
    hold,
    dmin,
    t,
    crit,
    onset,
    pts,
    btn,
    wear,
    a0,
    a1,
    ar,
    scene,
    hand,
    site,
    near,
    TT,
    TH,
    TB,
    ET,
    EH,
    EB,
    w_score,
    bonus,
    base,
    setout,
    tick,
    day,
):
    n, m = len(t), len(base)
    st = np.zeros(n, np.int8)  # 0 not yet, 1 waiting, 2 assigned, 3 left/served
    arr = np.full(n, np.nan)
    pri = np.zeros(n, np.int64)
    sc = np.zeros(n)
    taken = np.zeros(n, np.int64)
    flg = np.zeros(n, np.bool_)
    s0 = np.zeros(n)
    free_at = np.zeros(m)
    loc = -base - 1  # loc < 0: base -loc-1; 0..S-1 site; >= S hospital
    job = np.full(m, -1)
    leave = np.zeros(m)
    S = TT.shape[0]
    moves = wrong = 0
    busy = busy_day = 0.0
    nxt = done = 0
    clock = 0.0
    lo = 0

    def tr(l, s):
        return TB[-l - 1, s] if l < 0 else (TT[l, s] if l < S else TH[s, l - S])

    def es(l, s):
        return EB[-l - 1, s] if l < 0 else (ET[l, s] if l < S else EH[s, l - S])  # what the dispatcher believes

    while done < n:
        clock += tick
        while nxt < n and t[nxt] <= clock:
            st[nxt] = 1
            nxt += 1
        for k in range(m):  # teams that set off now
            j = job[k]
            if j >= 0 and clock >= leave[k]:
                arr[j] = clock + tr(loc[k], site[j])
                st[j] = 3
                done += 1
                end = arr[j] + scene[j]
                loc[k] = site[j]
                if crit[j] and arr[j] >= onset[j]:
                    end += TH[site[j], near[site[j]]] + hand[j]
                    loc[k] = S + near[site[j]]
                free_at[k] = end
                job[k] = -1
                busy += end - leave[k] + setout
                busy_day += max(0.0, min(end, day) - min(leave[k] - setout, day))
        while lo < nxt and st[lo] == 3:
            lo += 1
        q = [0]
        q.pop()
        for i in range(lo, nxt):
            if st[i] == 1:
                f, r, h = flag(i, clock, mode, a0, a1, ar, wear, onset)
                w = clock - t[i]
                x = pts[i] + (btn[i] if mode else 0) + (30 if f else 0) + (min(20, 2 * int(w // 5)) if w >= 5 else 0)
                sc[i] = min(100, x)
                flg[i] = f
                s0[i] = min(100, x - (30 if f else 0))
                pri[i] = 5 - (x >= 15) - (x >= 30) - (x >= 45) - (x >= 60)
                q.append(i)
        while len(q):
            fr = [k for k in range(m) if job[k] < 0 and free_at[k] <= clock]
            if not len(fr):
                break
            bi, bk, bv = -1, -1, 1e18
            if order == 4:
                for i in q:
                    for k in fr:
                        d = es(loc[k], site[i]) - (
                            w_score * sc[i] if bonus < 0 else w_score * s0[i] + (bonus if flg[i] else 0.0)
                        )
                        if d < bv:
                            bi, bk, bv = i, k, d
            elif order == 1 or order == 3:
                al = False
                if order == 3:
                    for i in q:
                        al = al or flg[i]
                for i in q:
                    if al and not flg[i]:
                        continue
                    for k in fr:
                        d = es(loc[k], site[i])
                        if d < bv:
                            bi, bk, bv = i, k, d
            elif order == 5:
                top = 9
                for i in q:
                    top = min(top, pri[i])
                for i in q:
                    if pri[i] != top:
                        continue
                    for k in fr:
                        d = es(loc[k], site[i])
                        if d < bv:
                            bi, bk, bv = i, k, d
            else:
                bi = q[0]
                if order == 2:
                    for i in q:
                        if (pri[i], -sc[i], t[i]) < (pri[bi], -sc[bi], t[bi]):
                            bi = i
                for k in fr:
                    d = es(loc[k], site[bi])
                    if d < bv:
                        bk, bv = k, d
            st[bi] = 2
            job[bk] = bi
            leave[bk] = clock + setout
            q.remove(bi)
        if move and len(q):  # no free team: may an assigned one be moved?
            for _, _, _, i in sorted([(pri[z], -sc[z], t[z], z) for z in q if flg[z]]):
                f, r, h = flag(i, clock, mode, a0, a1, ar, wear, onset)
                if move == 2 and (pri[i] != 1 or sc[i] < smin or r < rmin or h * 60 < hold):
                    continue
                bk = -1
                for k in range(m):
                    j = job[k]
                    if j < 0 or flg[j] or pri[j] <= pri[i] or (move == 2 and pri[j] < dmin):
                        continue
                    if bk < 0 or (-pri[j], sc[j]) < (-pri[job[bk]], sc[job[bk]]):
                        bk = k
                if bk < 0:
                    continue
                j = job[bk]
                st[j] = 1
                taken[j] += 1
                job[bk] = i
                st[i] = 2
                moves += 1
                if not (crit[i] and clock >= onset[i]):
                    wrong += 1
    return arr - t, taken, moves, wrong, busy, busy_day


class City:
    def __init__(self, npz):
        z = np.load(npz)
        self.z = {k: z[k] for k in z.files}

    def matrices(self, p):
        r = p['roads']
        s = p['sites']
        return self.z[f'TT_{s}_{r}'], self.z[f'TH_{s}_{r}'], self.z[f'TB_{s}_{r}']


def base_of(m):  # teams spread over Trident's five bases
    return np.array([0, 2, 1, 3, 4] * (m // 5 + 1))[:m].astype(np.int64)


def one(p, city, seed, rules=RULES):
    rng = np.random.default_rng(seed)
    v = victims(p, rng)
    TT, TH, TB = city.matrices(p)
    ET, EH, EB = city.matrices(dict(p, roads='dry')) if p.get('plan') == 'dry' else (TT, TH, TB)
    if p.get('noise', 0) > 0:  # the dispatcher's estimate of each trip is off by a random factor, fixed for the day
        r2 = np.random.default_rng([seed, 7])
        ET, EH, EB = [x * np.exp(r2.normal(0, p['noise'], x.shape)) for x in (ET, EH, EB)]
    if p.get('zero'):
        TT, TH, TB = TT * 0, TH * 0, TB * 0
        ET, EH, EB = TT, TH, TB
    site = (v['usite'] * len(TT)).astype(np.int64)
    near = TH.argmin(1)
    out = {}
    for name, a in rules.items():
        w, taken, mv, wr, busy, bday = run(
            a[0],
            a[1],
            a[2],
            float(a[3]),
            float(a[4]),
            float(a[5]),
            a[6],
            v['t'],
            v['crit'],
            v['onset'],
            v['pts'].astype(np.int64),
            v['btn'].astype(np.int64),
            v['wear'],
            v['a0'],
            v['a1'],
            v['ar'],
            v['scene'],
            v['hand'],
            site,
            near,
            TT,
            TH,
            TB,
            ET,
            EH,
            EB,
            float(a[7]) if len(a) > 7 else 0.0,
            float(a[8]) if len(a) > 8 else -1.0,
            base_of(p['teams']),
            p['setout'],
            p.get('tick', TICK),
            p['hours'] * 60.0,
        )
        c = v['crit']
        cw = c & v['wear']
        n = len(w)
        late = c & (v['onset'] > v['t'])
        late_ok = v['t'] + w >= v['onset']
        bad = np.maximum(0, v['t'] + w - np.where(c, v['onset'], np.inf))
        m = lambda x: float(x.mean()) if len(x) else np.nan
        out[name] = [
            m(w[c]),
            float(np.percentile(w[c], 90)) if c.any() else np.nan,
            100 * m((w[c] <= 60) * 1.0),
            m(w[cw]),
            m(w[late & v['wear']]),
            m(w[~c]),
            100 * wr / n,
            100 * mv / n,
            m(w[taken > 0]),
            float(busy / (p['teams'] * max(p['hours'] * 60, 1))),
            m(w),
            float(np.max(w)),
            m(w[~c & v['wear']]),
            m(w[~c & ~v['wear']]),
            m(w[c & ~v['wear']]),
            float(bday / (p['teams'] * max(p['hours'] * 60, 1))),
            m(w[c & late_ok]),
            m(w[cw & late_ok]),
            100 * m(late_ok[c] * 1.0),
            m(bad[c]),
            m(bad[cw]),
        ] + [100 * m(np.exp(-bad[z] / h)) for h in (30.0, 60.0, 120.0) for z in (c, cw)]
    return out


COLS = [
    'crit_wait',
    'crit_p90',
    'crit_within60',
    'crit_wearer_wait',
    'crit_wearer_late_wait',
    'other_wait',
    'wrong_per100',
    'moves_per100',
    'taken_wait',
    'busy',
    'all_wait',
    'max_wait',
    'other_wearer_wait',
    'other_nonwearer_wait',
    'crit_nonwearer_wait',
    'busy_day',
    'crit_at_arrival_wait',
    'crit_wearer_at_arrival_wait',
    'pct_crit_at_arrival',
    'min_critical',
    'min_critical_wearer',
    'keep30',
    'keep30_w',
    'keep60',
    'keep60_w',
    'keep120',
    'keep120_w',
]  # minutes spent critical; share kept if the chance falls by exp(-minutes/T)


def _job(a):
    p, npz, seeds, rules = a
    city = City(npz)
    return [list(one(p, city, s, rules).values()) for s in seeds]


def many(p, npz, reps, rules=RULES, seed0=1000, procs=4, pool=None):
    seeds = np.arange(seed0, seed0 + reps)
    jobs = [(p, npz, s, rules) for s in np.array_split(seeds, procs)]
    r = pool.map(_job, jobs) if pool else [_job(j) for j in jobs]
    return np.array([x for y in r for x in y])  # reps x rules x cols
