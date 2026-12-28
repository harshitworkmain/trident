"""Choose w of the distance-and-urgency rule on pilot seeds (5000-5399, never used elsewhere). Measure: all critical people.
Usage: tune_w.py <none|held>"""

import sys
from sim import *

G = [0.0, 0.05, 0.1, 0.15, 0.2, 0.3, 0.4, 0.5, 0.75, 1.0, 1.5, 2.0, 3.0, 5.0]
mode = {'none': 0, 'held': 2}[sys.argv[1]]
R = {f'{w}': (mode, 4, 0, 0, 0, 0, 0, w) for w in G} | {
    'nearest': RULES['R2'],
    'score': RULES['R3'] if mode == 0 else RULES['R5'],
}
for tm in (13, 12):
    x = many(BASE | dict(teams=tm), 'travel.npz', 400, R, seed0=5000, procs=1)
    for i, n in enumerate(R):
        d = x[:, i, 0] - x[:, len(G), 0]
        print(
            sys.argv[1],
            tm,
            f'w={n:8s} critical {np.nanmean(x[:, i, 0]):6.2f}  minus nearest {np.nanmean(d):6.2f} +-{1.96 * np.nanstd(d) / 20:.2f}  crit wearers {np.nanmean(x[:, i, 3]):6.2f} everyone {np.nanmean(x[:, i, 10]):6.2f} max {np.nanmean(x[:, i, 11]):6.1f}',
            flush=True,
        )
