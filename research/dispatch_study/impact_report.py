"""Fall model against a plain impact threshold, both followed by the engine's stillness rule. Usage: impact_report.py <out folder of impact_rule.py> [csv]
The rule below repeats fusion.py for one state; it is checked against the engine's own output at both model settings."""

import sys
import numpy as np
from pathlib import Path
from numba import njit

D = 1.5
W = 120.0
S = 30.0
EXIT = 30.0


@njit(cache=False)
def rule(hit, m, s):
    n = len(hit)
    on = np.zeros(n, np.bool_)
    still = -1.0
    it = -1e9
    ig = 0.0
    active = False
    fs = -1.0
    for i in range(n):
        t = i * D
        if np.isfinite(s[i]):
            if s[i] < 0.03:
                still = t if still < 0 else still
            else:
                still = -1.0
        if hit[i]:
            j = i
            pk = 0.0
            while j >= 0 and t - j * D <= PK:
                if np.isfinite(m[j]) and m[j] > pk:
                    pk = m[j]
                j -= 1
            if it < -1e8 or t - it > 5 or pk > ig:
                it, ig = t, pk
        c = t - it <= W and still >= 0 and still >= it - 3 and t - still >= S
        if c:
            fs = -1.0
            active = True
        elif active:
            if fs < 0:
                fs = t
            if t - fs >= EXIT:
                active = False
        on[i] = active
    return on


PK = 6.0
if __name__ == '__main__':
    Z = [np.load(f, allow_pickle=True) for f in sorted(Path(sys.argv[1]).glob('P*.npz'))]
    H = np.array([len(z['p']) for z in Z]) * D / 3600
    P = [(np.nan_to_num(z['p'].astype(float)), z['m'].astype(float), z['s'].astype(float)) for z in Z]
    F = np.load(Path(sys.argv[1]) / 'hifd.npy', allow_pickle=True)
    y = np.array([r[0] for r in F], bool)
    starts = lambda o: int((o & ~np.r_[False, o[:-1]]).sum())
    for k, thr in (('s72', 0.72), ('s60', 0.60)):
        bad = sum(int((rule(p >= thr, m, s) != (z[k] == 'CONCUSSIVE_STASIS')).sum()) for (p, m, s), z in zip(P, Z))
        print('check against the engine', thr, 'frames that differ:', bad)
    idx = np.random.default_rng(1).integers(0, len(H), (10000, len(H)))
    rows = []
    print(len(H), 'people', H.sum().round(1), 'h;', y.sum(), 'falls', (~y).sum(), 'other trials')

    def go(kind, thr):
        e = np.array([starts(rule((p if kind == 'model' else np.nan_to_num(m)) >= thr, m, s)) for p, m, s in P])
        d = np.array(
            [
                rule(
                    (np.nan_to_num(r[4]) if kind == 'model' else np.nan_to_num(r[3].astype(float))) >= thr,
                    r[3].astype(float),
                    r[2].astype(float),
                ).any()
                for r in F
            ]
        )
        b = 8 * e[idx].sum(1) / H[idx].sum(1)
        rows.append(
            (
                kind,
                thr,
                8 * e.sum() / H.sum(),
                *np.percentile(b, [2.5, 97.5]),
                100 * d[y].mean(),
                100 * d[~y].mean(),
                int(d[y].sum()),
                int(d[~y].sum()),
            )
        )
        return e, d

    R = {}
    for t in (0.3, 0.4, 0.5, 0.6, 0.65, 0.72, 0.8, 0.85, 0.9, 0.95):
        R['model', t] = go('model', t)
    for t in (1.5, 1.75, 2, 2.25, 2.5, 2.75, 3, 3.25, 3.5, 4, 4.5, 5, 6, 7, 8):
        R['impact', t] = go('impact', t)
    for r in rows:
        print(
            '%-6s %5.2f  false alarms per 8 h %.3f (%.3f-%.3f)  falls %.1f%% (%d)  other trials %.1f%% (%d)'
            % (r[0], r[1], *r[2:6], r[7], r[6], r[8])
        )
    np.save(Path(sys.argv[1]) / 'curve.npy', np.array(rows, dtype=object), allow_pickle=True)
    if len(sys.argv) > 2:
        Path(sys.argv[2]).write_text(
            'detector,threshold,false_alarms_per_8h,low,high,falls_pct,other_trials_pct,falls_n,other_n\n'
            + '\n'.join(','.join(str(round(x, 4) if not isinstance(x, str) else x) for x in r) for r in rows)
        )
