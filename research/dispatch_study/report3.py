"""Summary of the second-review runs. Usage: report3.py <folder>"""

import sys
import numpy as np
from sim import COLS, RULES

Z = [np.load(f'{sys.argv[1]}/part{i}.npz') for i in range(4)]
J = COLS.index
N = list(RULES)
g = np.random.default_rng(1)


def ci(d):
    d = d[np.isfinite(d)]
    b = d[g.integers(0, len(d), (4000, len(d)))].mean(1)
    return f'{d.mean():6.2f} ({np.percentile(b, 2.5):.2f} to {np.percentile(b, 97.5):.2f})'


for k in Z[0].files:
    x = np.concatenate([z[k] for z in Z])
    print('\n##', k, x.shape[0])
    for r in N:
        print(
            f'{r:4s}',
            *[
                f"{c}={np.nanmean(x[:, N.index(r), J(c)]):.2f}"
                for c in (
                    'crit_wait',
                    'crit_wearer_wait',
                    'crit_nonwearer_wait',
                    'all_wait',
                    'max_wait',
                    'min_critical',
                    'keep30',
                    'keep60',
                    'keep120',
                )
            ],
        )
    for a, b in (
        ('R3', 'R5'),
        ('R3', 'R4'),
        ('R3', 'R2'),
        ('R3', 'R13'),
        ('R3', 'R16'),
        ('R16', 'R13'),
        ('R16', 'R2'),
        ('R16', 'R17'),
        ('R13', 'R14'),
        ('R2', 'R11'),
        ('R1', 'R3'),
        ('R1', 'R16'),
    ):
        print(
            f'saved {b} over {a}:',
            *[
                f"{c} {ci(x[:, N.index(a), J(c)]-x[:, N.index(b), J(c)])};"
                for c in ('crit_wait', 'crit_wearer_wait', 'min_critical')
            ],
            'keep60',
            ci(x[:, N.index(b), J('keep60')] - x[:, N.index(a), J('keep60')]),
        )
    if k == 'oat|main':
        i = N.index('R6')
        mv, wr = [c for c in COLS if 'mov' in c or 'wrong' in c][:2]
        print(mv, wr, [c for c in COLS])
        a, b = x[:, i, J(mv)], x[:, i, J(wr)]
        ix = g.integers(0, len(a), (4000, len(a)))
        print('wrong share', b.sum() / a.sum(), np.percentile(b[ix].sum(1) / a[ix].sum(1), [2.5, 97.5]))
