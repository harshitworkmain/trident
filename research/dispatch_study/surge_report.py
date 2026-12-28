"""Summary of surge.py. Usage: surge_report.py <results_v3>"""

import sys
import numpy as np
from sim import COLS

J = COLS.index
g = np.random.default_rng(1)
Z = [np.load(f'{sys.argv[1]}/surge{i}.npz') for i in range(4)]
N = list(Z[0]['names'])


def ci(d):
    d = d[np.isfinite(d)]
    b = d[g.integers(0, len(d), (10000, len(d)))].mean(1)
    return f'{d.mean():.1f} ({np.percentile(b, 2.5):.1f} to {np.percentile(b, 97.5):.1f})'


for k in Z[0].files[1:]:
    x = np.concatenate([z[k] for z in Z])
    c = lambda n, m: x[:, N.index(n), J(m)]
    print(
        k,
        'R3',
        round(np.nanmean(c('R3', 'crit_wait')), 1),
        'R13',
        round(np.nanmean(c('R13', 'crit_wait')), 1),
        ' | '.join(
            f"{a}-{b} all {ci(c(a, 'crit_wait')-c(b, 'crit_wait'))} wearers {ci(c(a, 'crit_wearer_wait')-c(b, 'crit_wearer_wait'))}"
            for a, b in (('R3', 'R5'), ('R16', 'R17'), ('R13', 'R14'))
        ),
    )
