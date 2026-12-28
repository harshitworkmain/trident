"""Summary of recount_heldout.py. Usage: python recount_report.py <out folder> [csv]"""

import sys
import numpy as np
from pathlib import Path

F = sorted(Path(sys.argv[1]).glob('*.npz'))
D = 1.5
Z = [np.load(f, allow_pickle=True) for f in F]
P = [z['p'] for z in Z]
H = np.array([len(p) for p in P]) * D / 3600
n = len(P)
idx = np.random.default_rng(1).integers(0, n, (10000, n))


def model(p, thr, gap):
    t = np.flatnonzero(np.nan_to_num(p) >= thr) * D
    return 0 if not len(t) else 1 + int((np.diff(t) > gap).sum())


def engine(s, gap=0):
    on = s == 'CONCUSSIVE_STASIS'
    a = np.flatnonzero(on & ~np.r_[False, on[:-1]])
    b = np.flatnonzero(on & ~np.r_[on[1:], False])
    return 0 if not len(a) else 1 + int(((a[1:] - b[:-1]) * D > gap).sum())


def line(name, e):
    b = 8 * e[idx].sum(1) / H[idx].sum(1)
    print(
        f'{name:42s} {e.sum():4d} per 8 h {8*e.sum()/H.sum():.3f} ({np.percentile(b, 2.5):.3f}-{np.percentile(b, 97.5):.3f}) people with none {np.mean(e == 0):.2f} max {e.max()}'
    )


print(n, 'people', round(H.sum(), 2), 'hours')
rows = [H]
names = ['hours']
for thr, k in ((0.72, 's72'), (0.60, 's60')):
    base = {}
    for g in (10, 60, 120, 150, 300):
        base[g] = np.array([model(p, thr, g) for p in P])
        line(f'model alone {thr}, merged within {g} s', base[g])
        rows.append(base[g])
        names.append(f'model{k[1:]}_{g}s')
    for g in (0, 120, 150):
        e = np.array([engine(z[k], g) for z in Z])
        line(f'engine {thr}, merged within {g} s', e)
        rows.append(e)
        names.append(f'engine{k[1:]}_{g}s')
        for m in ((10, 120, 150) if g == 0 else (g,)):
            r = 1 - e[idx].sum(1) / base[m][idx].sum(1)
            print(
                f'     fewer than model merged {m} s: {100*(1-e.sum()/base[m].sum()):.1f}% ({100*np.percentile(r, 2.5):.1f}-{100*np.percentile(r, 97.5):.1f})'
            )
if len(sys.argv) > 2:
    np.savetxt(
        sys.argv[2],
        np.c_[[f.stem for f in F], np.array(rows).T.round(4).astype(str)],
        fmt='%s',
        delimiter=',',
        header='person,' + ','.join(names),
        comments='',
    )
