"""Driving-time tables on Trident's Chennai road graph for four road conditions. Usage: travel.py <repo root> <out.npz>"""

import sys
import numpy as np
from multiprocessing import Pool

sys.path.insert(0, sys.argv[1])
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra, connected_components
from src.routing.engine import RoadGraph, load_destinations

g = RoadGraph.load()
BASES = [(13.0067, 80.2575), (12.9791, 80.2210), (13.0500, 80.2824), (13.1180, 80.2330), (13.0418, 80.2341)]
depth_kmh = lambda mm: 0.0009 * mm * mm - 0.5529 * mm + 86.9448  # Pregnolato et al. 2017
cond = {
    'dry': None,
    'shallow': depth_kmh(100),
    'mid': depth_kmh(200),
    'severe': 4.0,
}  # 4 km/h = Trident's flooded progress


def graph(k):
    kmh = g.kmh.copy()
    if cond[k] is not None:
        kmh[g.past_flood] = np.minimum(kmh[g.past_flood], cond[k])
    w = (g.length / (kmh * 1000 / 60))[g.ids % g.m]
    o = np.lexsort((w, g.pair))
    first = np.r_[True, np.diff(g.pair[o]) > 0]
    b = o[first]
    return csr_matrix((np.maximum(w[b], 1e-6), (g.src[b], g.dst[b])), shape=(g.n, g.n))


def work(a):
    k, nodes, targets = a
    return dijkstra(graph(k), indices=nodes)[:, targets].astype(np.float32)


if __name__ == '__main__':
    rng = np.random.default_rng(7)
    _, lab = connected_components(graph('dry'), directed=True, connection='strong')
    big = lab == np.bincount(lab).argmax()
    x, y = g.node.T
    box = (x > 80.15) & (x < 80.30) & (y > 12.88) & (y < 13.15) & big
    u = np.zeros(g.m, int)
    v = u.copy()
    u[g.ids % g.m], v[g.ids % g.m] = g.src, g.dst
    fl = np.zeros(g.n, bool)
    fl[u[g.past_flood]] = fl[v[g.past_flood]] = True
    sites = {
        'flooded': rng.choice(np.flatnonzero(box & fl), 300, replace=False),
        'spread': rng.choice(np.flatnonzero(box), 300, replace=False),
    }
    bn = np.flatnonzero(big)
    from scipy.spatial import cKDTree

    tr = cKDTree(g._xy(g.node[bn]))
    snap = lambda la, ln: bn[tr.query(g._xy(np.array([ln, la])))[1]]
    B = np.array([snap(*b) for b in BASES])
    H = np.array([snap(la, ln) for _, la, ln in load_destinations()])
    out, jobs, keys = {}, [], []
    allt = {s: np.r_[n, H] for s, n in sites.items()}
    for s, n in sites.items():
        for k in cond:
            for part in np.array_split(np.r_[n, H, B], 4):
                jobs.append((k, part, allt[s]))
                keys.append((s, k))
    with Pool(4) as pool:
        res = pool.map(work, jobs, chunksize=1)
    for s in sites:
        for k in cond:
            D = np.concatenate([r for r, kk in zip(res, keys) if kk == (s, k)])
            out[f'TT_{s}_{k}'] = D[:300, :300].astype(float)
            out[f'TB_{s}_{k}'] = D[-5:, :300].astype(float)
            out[f'TH_{s}_{k}'] = D[:300, 300:].astype(float)  # site -> hospital (also used for the way back)
            print(
                s,
                k,
                'site-site median',
                np.median(D[:300, :300]).round(1),
                'base-site',
                np.median(D[-5:, :300]).round(1),
                np.isfinite(D).all(),
            )
    out['site_flooded'] = g.node[sites['flooded']]
    out['site_spread'] = g.node[sites['spread']]
    print('flooded km', g.length[g.past_flood].sum() / 1000, {k: v for k, v in cond.items()})
    np.savez_compressed(sys.argv[2], **out)
