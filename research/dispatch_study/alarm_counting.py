"""Earlier estimate of the fall model's false alarms, on training-side people (the final count is recount_heldout.py).

Usage: alarm_counting.py <fall_oof.parquet>   (out-of-fold predictions written by the model training; not in the repository)
"""

import sys
import pandas as pd
import numpy as np

d = pd.read_parquet(
    sys.argv[1],
    columns=['dataset', 'subject', 'trial', 'end_frame', 'y', 'winner_p1'],
)
c = d[d.dataset == 'capture24'].copy()
c['subject'] = c.subject.astype(str)
c['trial'] = c.trial.astype(str)
print('people', c.subject.nunique(), 'trials', c.trial.nunique(), 'windows', len(c))
g = c.groupby(['subject', 'trial'], observed=True).end_frame
print(g.agg(['min', 'max', 'count']).describe().T)
print(c.sort_values(['subject', 'trial', 'end_frame']).groupby('subject').end_frame.diff().value_counts().head(8))
w = c.sort_values(['subject', 'end_frame'])
hrs = (w.groupby('subject').end_frame.max() + 1).sum() * 1.5 / 3600
print('hours', hrs)
rng = np.random.default_rng(1)
ppl = w.subject.unique()
H = (w.groupby('subject').end_frame.max() + 1).reindex(ppl).to_numpy() * 1.5 / 3600


def ev(thr, gap):
    out = []
    for s in ppl:
        t = w.loc[(w.subject == s) & (w.winner_p1 >= thr), 'end_frame'].to_numpy() * 1.5
        out.append(0 if not len(t) else 1 + int((np.diff(t) > gap).sum()))
    return np.array(out)


base = {}
for thr in (0.72, 0.6):
    for gap in (10, 60, 120, 150, 300):
        e = ev(thr, gap)
        base[thr, gap] = e
        idx = rng.integers(0, len(ppl), (4000, len(ppl)))
        b = 8 * e[idx].sum(1) / H[idx].sum(1)
        r = e[idx].sum(1) / base[thr, 10][idx].sum(1)
        print(
            thr,
            gap,
            e.sum(),
            'per 8h %.3f (%.3f-%.3f)' % (8 * e.sum() / H.sum(), *np.percentile(b, [2.5, 97.5])),
            'share of 10 s count %.3f (%.3f-%.3f)' % (e.sum() / base[thr, 10].sum(), *np.percentile(r, [2.5, 97.5])),
        )
e = base[0.72, 150]
print('overdispersion var/mean', e.var(ddof=1) / e.mean(), 'zero share', (e == 0).mean())
