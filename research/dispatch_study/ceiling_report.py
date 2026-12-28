"""Summary of ceiling.py and impact_sim.py. Usage: ceiling_report.py <results_v3>"""

import numpy as np
import sys
from sim import COLS

J = COLS.index
g = np.random.default_rng(1)


def ci(d):
    d = d[np.isfinite(d)]
    b = d[g.integers(0, len(d), (4000, len(d)))].mean(1)
    return f'{d.mean():.2f} ({np.percentile(b, 2.5):.2f} to {np.percentile(b, 97.5):.2f})'


Z = [np.load(f'{sys.argv[1]}/ceiling{i}.npz') for i in range(4)]
N = list(Z[0]['names'])
c = lambda x, n, m: x[:, N.index(n), J(m)]
for s in ('13 teams', '11 teams', 'peaked'):
    for w in ('0.3', '1.0'):
        P = np.concatenate([z[f'{s}|{w}|pilot'] for z in Z])
        M = np.concatenate([z[f'{s}|{w}|main'] for z in Z])
        out = []
        for m in ('held', 'perfect'):
            pil = {n: np.nanmean(c(P, n, 'crit_wait')) for n in N if n.startswith(m)}
            b = min(pil, key=pil.get)
            for n in dict.fromkeys([m + '6', b]):
                out.append(
                    f"{n}{' (best on pilot)' if n == b else ''}: all {ci(c(M, 'R13', 'crit_wait')-c(M, n, 'crit_wait'))} wearers {ci(c(M, 'R13', 'crit_wearer_wait')-c(M, n, 'crit_wearer_wait'))} keep60 {ci(c(M, n, 'keep60')-c(M, 'R13', 'keep60'))}"
                )
        print(s, w, 'R13', round(np.nanmean(c(M, 'R13', 'crit_wait')), 1), '\n   ' + '\n   '.join(out))
Z = [np.load(f'{sys.argv[1]}/impact{i}.npz') for i in range(4)]
N = list(Z[0]['names'])
for k in ('main', 'falls'):
    x = np.concatenate([z[k] for z in Z])
    for a, b in (('R3', 'R4'), ('R3', 'R5'), ('R16', 'R17'), ('R13', 'R14')):
        print(
            'impact 6 g',
            k,
            a,
            b,
            ci(c(x, a, 'crit_wait') - c(x, b, 'crit_wait')),
            'wearers',
            ci(c(x, a, 'crit_wearer_wait') - c(x, b, 'crit_wearer_wait')),
            'no device',
            ci(c(x, a, 'crit_nonwearer_wait') - c(x, b, 'crit_nonwearer_wait')),
        )
