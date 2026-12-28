"""Summary of uncertainty.py. Usage: unc_report.py <results_v2>"""

import sys
import json
import numpy as np
from sim import COLS

U = [np.load(f'{sys.argv[1]}/unc{i}.npz') for i in range(4)]
X = np.concatenate([u['x'] for u in U])
P = [json.loads(p) for u in U for p in u['p']]
NR = ['R2', 'R3', 'R4', 'R5', 'R11', 'R13', 'R14']
mu = np.nanmean(X, 1)
se = lambda a, b, c: np.nanstd(X[:, :, NR.index(a), c] - X[:, :, NR.index(b), c], axis=1, ddof=1) / X.shape[1] ** 0.5
b = 100 * mu[:, 1, COLS.index('busy')]
print(
    X.shape,
    'load quantiles',
    np.percentile(b, [0, 10, 25, 50, 75, 90, 100]).round(0),
    'share over 100%',
    (b > 100).mean(),
)
for a, c in (('R3', 'R5'), ('R3', 'R4'), ('R13', 'R14'), ('R2', 'R11'), ('R3', 'R13'), ('R3', 'R2'), ('R2', 'R13')):
    for j, n in ((0, 'all critical'), (3, 'wearers'), (14, 'critical non-wearers')):
        g = mu[:, NR.index(a), j] - mu[:, NR.index(c), j]
        s = se(a, c, j)
        q = (
            lambda m: f'n={m.sum()} median {np.median(g[m]):.2f} (5-95%: {np.percentile(g[m], 5):.2f} to {np.percentile(g[m], 95):.2f}) >0: {100 * (g[m] > 0).mean():.0f}% >1min: {100 * (g[m] > 1).mean():.0f}%'
        )
        print(
            f'{c} saves vs {a} {n:20s}| all',
            q(b > -1),
            '| load<80',
            q(b < 80),
            '| 80-100',
            q((b >= 80) & (b <= 100)),
            '| >100',
            q(b > 100),
            '| clear harm %.1f%%' % (100 * (g + 1.96 * s < 0).mean()),
        )
