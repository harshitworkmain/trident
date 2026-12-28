"""Paired comparison at settings nobody chose on these recordings: fall model at 0.72 against the platform's own 'severe impact' limit of 6 g.
Usage: impact_compare.py <trident repo root> <out folder of impact_rule.py>"""

import sys
import numpy as np
from pathlib import Path

sys.path.insert(0, sys.argv[1])
sys.path.insert(0, str(Path(__file__).resolve().parent))
from src.ml.wearable.data.loaders import load_hifd
from impact_report import rule, D

Z = [np.load(f, allow_pickle=True) for f in sorted(Path(sys.argv[2]).glob('P*.npz'))]
H = np.array([len(z['p']) for z in Z]) * D / 3600
F = np.load(Path(sys.argv[2]) / 'hifd.npy', allow_pickle=True)
y = np.array([r[0] for r in F], bool)
sub = np.array([r.subject for r in load_hifd()])
g = np.random.default_rng(1)
f = lambda a: np.nan_to_num(a.astype(float))
starts = lambda o: int((o & ~np.r_[False, o[:-1]]).sum())


def merged(t, gap):
    return 0 if not len(t) else 1 + int((np.diff(t) > gap).sum())


E = {}
Dt = {}
A = {}
L = {}
for n, k, thr in (
    ('model 0.72', 'p', 0.72),
    ('model 0.60', 'p', 0.60),
    ('impact 6 g', 'm', 6.0),
    ('impact 5 g', 'm', 5.0),
):
    on = [rule(f(z[k]) >= thr, z['m'].astype(float), z['s'].astype(float)) for z in Z]
    E[n] = np.array([starts(o) for o in on])
    A[n] = np.array([merged(np.flatnonzero(f(z[k]) >= thr) * D, 10) for z in Z])
    r = [rule(f(x[4] if k == 'p' else x[3]) >= thr, x[3].astype(float), x[2].astype(float)) for x in F]
    Dt[n] = np.array([o.any() for o in r])
    L[n] = np.array([o.sum() * D for o in r])
ix = g.integers(0, len(H), (10000, len(H)))
U = np.unique(sub[y])
T = {u: np.flatnonzero(y & (sub == u)) for u in U}
bs = [np.concatenate([T[u] for u in g.choice(U, len(U))]) for _ in range(5000)]
q = lambda b: '(%.3f to %.3f)' % tuple(np.percentile(b, [2.5, 97.5]))
UA = np.unique(sub[~y])
TA = {u: np.flatnonzero(~y & (sub == u)) for u in UA}
ba = [np.concatenate([TA[u] for u in g.choice(UA, len(UA))]) for _ in range(5000)]
print(len(U), 'people with falls')
for n in E:
    print(
        n,
        'false alarms per 8 h %.3f' % (8 * E[n].sum() / H.sum()),
        q(8 * E[n][ix].sum(1) / H[ix].sum(1)),
        'without the stillness rule %.2f' % (8 * A[n].sum() / H.sum()),
        q(8 * A[n][ix].sum(1) / H[ix].sum(1)),
        'falls %.3f' % Dt[n][y].mean(),
        q([Dt[n][b].mean() for b in bs]),
        'other %.3f' % Dt[n][~y].mean(),
        q([Dt[n][b].mean() for b in ba]),
        'people with none',
        (E[n] == 0).mean().round(2),
        'max',
        E[n].max(),
    )
d = lambda a, b: print(
    f'{b} minus {a}: falls',
    (Dt[b][y].mean() - Dt[a][y].mean()).round(3),
    q([Dt[b][i].mean() - Dt[a][i].mean() for i in bs]),
    'false alarms',
    round(8 * (E[b].sum() - E[a].sum()) / H.sum(), 3),
    q(8 * (E[b][ix].sum(1) - E[a][ix].sum(1)) / H[ix].sum(1)),
    'other',
    (Dt[b][~y].mean() - Dt[a][~y].mean()).round(3),
    q([Dt[b][i].mean() - Dt[a][i].mean() for i in ba]),
)
d('model 0.72', 'impact 6 g')
d('model 0.60', 'impact 5 g')
i = Dt['impact 6 g'] & y
m = Dt['model 0.72'] & y
print(
    'falls: both',
    (i & m).sum(),
    'impact only',
    (i & ~m).sum(),
    'model only',
    (m & ~i).sum(),
    'neither',
    (y & ~i & ~m).sum(),
)
