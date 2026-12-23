"""Build data/geo/chennai_roads.npz: drivable road graph + how flood-prone the ground under each road is.

    pip install pyarrow rasterio scipy
    python -m src.routing.build                     # needs internet, ~3 min; serving never runs this

Sources (all free, no key)
- roads, waterways : Overture Maps (OpenStreetMap data, ODbL - credit "© OpenStreetMap contributors, Overture Maps")
- terrain          : Copernicus DEM GLO-30, 30 m surface model ("© DLR e.V. 2010-2014 and © Airbus Defence and
                     Space GmbH 2014-2018 provided under COPERNICUS by the European Union and ESA")

`susceptibility` (0..1) is a terrain screening index, not an inundation model: roads low relative to the nearest
waterway, or in a local hollow, score high; bridges score 0 and underpasses 1. Against streets
marked as flooded in 2015 it did no better than chance (check_floods.py). engine.py multiplies it by how wet conditions are right now.
"""

from __future__ import annotations

import argparse
import os
import tempfile
import urllib.request
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'data' / 'geo' / 'chennai_roads.npz'
BBOX = (80.09, 12.84, 80.35, 13.25)                       # lng0, lat0, lng1, lat1
BUCKET = 'overturemaps-us-west-2'
DEM_URL = ('https://copernicus-dem-30m.s3.amazonaws.com/Copernicus_DSM_COG_10_N{lat:02d}_00_E{lng:03d}_00_DEM/'
           'Copernicus_DSM_COG_10_N{lat:02d}_00_E{lng:03d}_00_DEM.tif')
# Typical city speeds, km/h (Chennai traffic, not the legal limit).
SPEED = {'motorway': 50, 'trunk': 35, 'primary': 28, 'secondary': 25, 'tertiary': 22, 'unclassified': 18,
         'residential': 15, 'living_street': 10, 'service': 10, 'unknown': 12}
CLASSES = list(SPEED)
# Name (as mapped, some only in Tamil) -> index in public_data.RIVERS
RIVERS = {'adyar river': 0, 'adyar creek': 0, 'cooum river': 1, 'கூவம்': 1, 'kosasthalaiyar river': 2,
          'kortallaiyar river': 2}
WATER_CLASSES = {'river', 'canal', 'drain', 'stream', 'lake', 'reservoir', 'ditch'}
CELL_M = 30.0


# ─── download ────────────────────────────────────────────────────────────────

def latest_release(fs) -> str:
    from pyarrow.fs import FileSelector
    return sorted(i.base_name for i in fs.get_file_info(FileSelector(f'{BUCKET}/release')))[-1]


def overture(kind: str, release: str, fs):
    import pyarrow.compute as pc
    import pyarrow.dataset as ds
    path = {'segment': 'theme=transportation/type=segment', 'water': 'theme=base/type=water'}[kind]
    d = ds.dataset(f'{BUCKET}/release/{release}/{path}', filesystem=fs, format='parquet')
    f = pc.field
    box = ((f('bbox', 'xmin') < BBOX[2]) & (f('bbox', 'xmax') > BBOX[0])
           & (f('bbox', 'ymin') < BBOX[3]) & (f('bbox', 'ymax') > BBOX[1]))
    return d.to_table(filter=box)


def dem(cache: Path):
    """(ground height array north-up, lat of row 0, lng of col 0, step in degrees) over BBOX."""
    import rasterio
    from rasterio.merge import merge
    files = []
    for lat in range(int(BBOX[1]), int(BBOX[3]) + 1):
        p = cache / f'dem_{lat}.tif'
        if not p.exists():
            urllib.request.urlretrieve(DEM_URL.format(lat=lat, lng=int(BBOX[0])), p)
        files.append(rasterio.open(p))
    z, tr = merge(files, bounds=BBOX)
    return z[0].astype(np.float32), tr.f, tr.c, tr.a


# ─── geometry ────────────────────────────────────────────────────────────────

def wkb_lines(buf: bytes):
    """Coordinate arrays of a little-endian WKB (multi)line or the rings of a (multi)polygon."""
    def u32(o):
        return int.from_bytes(buf[o:o + 4], 'little')

    def walk(o):
        kind = u32(o + 1) % 1000
        o += 5
        if kind == 1:
            return o + 16, []
        n = u32(o)
        o += 4
        out = []
        if kind == 2:
            return o + 16 * n, [np.frombuffer(buf, '<f8', 2 * n, o).reshape(-1, 2)]
        if kind == 3:
            for _ in range(n):
                m = u32(o)
                out.append(np.frombuffer(buf, '<f8', 2 * m, o + 4).reshape(-1, 2))
                o += 4 + 16 * m
            return o, out
        for _ in range(n):
            o, part = walk(o)
            out += part
        return o, out
    return walk(0)[1]


def seg_lengths(p: np.ndarray) -> np.ndarray:
    d = np.diff(p, axis=0)
    return np.hypot(d[:, 0] * 111_320 * np.cos(np.radians(p[:-1, 1])), d[:, 1] * 110_574)


def cut(p: np.ndarray, cum: np.ndarray, a: float, b: float) -> np.ndarray:
    """Part of polyline `p` between fractions a and b of its length."""
    t = cum / cum[-1]
    inner = p[(t > a + 1e-9) & (t < b - 1e-9)]
    ends = [np.array([np.interp(x, t, p[:, 0]), np.interp(x, t, p[:, 1])]) for x in (a, b)]
    return np.vstack([ends[0], inner, ends[1]])


# ─── graph ───────────────────────────────────────────────────────────────────

def denied(rules, heading) -> bool:
    """A blanket access denial for motor vehicles in this heading ('forward' / 'backward')."""
    for r in rules or []:
        if r.get('access_type') != 'denied' or r.get('between'):
            continue
        w = r.get('when') or {}
        if w.get('during') or w.get('using') or w.get('recognized') or w.get('vehicle'):
            continue
        if w.get('mode') and not {'vehicle', 'motor_vehicle', 'car', 'truck', 'emergency'} & set(w['mode']):
            continue
        if w.get('heading') in (None, heading):
            return True
    return False


def flags(row, at: float) -> set:
    out = set()
    for f in row['road_flags'] or []:
        lo, hi = f['between'] or (0.0, 1.0)
        if lo <= at <= hi:
            out |= set(f['values'] or [])
    return out


def edges(segments) -> dict:
    node, E, names = {}, [], {'': 0}
    cols = ['class', 'names', 'connectors', 'access_restrictions', 'road_flags', 'geometry', 'subtype']
    for r in segments.select(cols).to_pylist():
        if r['subtype'] != 'road' or r['class'] not in SPEED:
            continue
        fwd, back = not denied(r['access_restrictions'], 'forward'), not denied(r['access_restrictions'], 'backward')
        if not (fwd or back):
            continue
        p = wkb_lines(r['geometry'])[0]
        cum = np.concatenate([[0.0], np.cumsum(seg_lengths(p))])
        if cum[-1] <= 0:
            continue
        name = names.setdefault((r['names'] or {}).get('primary') or '', len(names))
        cons = sorted(r['connectors'] or [], key=lambda c: c['at'])
        for a, b in zip(cons, cons[1:]):
            if b['at'] - a['at'] < 1e-9:
                continue
            fl = flags(r, (a['at'] + b['at']) / 2)
            if 'is_under_construction' in fl:
                continue
            u, v = (node.setdefault(c['connector_id'], len(node)) for c in (a, b))
            q = cut(p, cum, a['at'], b['at'])
            E.append((u, v, float(seg_lengths(q).sum()), CLASSES.index(r['class']), name, fwd, back,
                      fl, q))
    return {'n': len(node), 'E': E, 'names': list(names)}


def largest_component(g: dict) -> dict:
    """Keep the largest strongly connected part, so every kept junction can reach every other one."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    u = [e[0] for e in g['E'] if e[5]] + [e[1] for e in g['E'] if e[6]]
    v = [e[1] for e in g['E'] if e[5]] + [e[0] for e in g['E'] if e[6]]
    _, lab = connected_components(coo_matrix((np.ones(len(u)), (u, v)), shape=(g['n'],) * 2), connection='strong')
    keep = lab == np.bincount(lab).argmax()
    new = np.cumsum(keep) - 1
    E = [(int(new[e[0]]), int(new[e[1]]), *e[2:]) for e in g['E'] if keep[e[0]] and keep[e[1]]]
    return {'n': int(keep.sum()), 'E': E, 'names': g['names']}


# ─── flood susceptibility ────────────────────────────────────────────────────

def terrain(water, cache: Path) -> dict:
    """Rasters over BBOX: susceptibility 0..1 and distance (m) to each named river."""
    from rasterio.features import rasterize
    from rasterio.transform import from_origin
    from scipy.ndimage import distance_transform_edt, minimum_filter, uniform_filter
    z, lat0, lng0, step = dem(cache)
    # The DEM is a surface model (it includes roofs and trees): the lowest cell within ~100 m approximates the street.
    ground = uniform_filter(minimum_filter(z, 7), 3)
    tr = from_origin(lng0, lat0, step, step)
    shapes, rivers = [], {i: [] for i in RIVERS.values()}
    for r in water.select(['class', 'names', 'geometry']).to_pylist():
        if r['class'] not in WATER_CLASSES:
            continue
        lines = [{'type': 'LineString', 'coordinates': p.tolist()} for p in wkb_lines(r['geometry']) if len(p) > 1]
        lines += [{'type': 'Polygon', 'coordinates': [p.tolist()]} for p in wkb_lines(r['geometry'])
                  if len(p) > 3 and (p[0] == p[-1]).all()]
        shapes += lines
        nm = ((r['names'] or {}).get('primary') or '').lower()
        for key, i in RIVERS.items():
            if key in nm:
                rivers[i] += lines
    wet = rasterize(shapes, z.shape, transform=tr, all_touched=True).astype(bool)
    dist, (ri, ci) = distance_transform_edt(~wet, return_indices=True)
    dist *= CELL_M
    above = np.clip(ground - ground[ri, ci], 0, None)                 # height above the nearest waterway
    hollow = np.clip((uniform_filter(ground, 33) - ground) / 3.0, 0, 1)   # below the ~1 km surroundings
    susc = np.clip(0.75 * np.exp(-above / 2.5) * np.exp(-dist / 1200) + 0.5 * hollow, 0, 1)
    river_d = {i: distance_transform_edt(~rasterize(s, z.shape, transform=tr, all_touched=True).astype(bool)) * CELL_M
               if s else np.full(z.shape, 1e6) for i, s in rivers.items()}
    return {'susc': susc, 'river_d': river_d, 'lat0': lat0, 'lng0': lng0, 'step': step}


def sample(t: dict, arr: np.ndarray, pts: np.ndarray) -> np.ndarray:
    r = np.clip(((t['lat0'] - pts[:, 1]) / t['step']).astype(int), 0, arr.shape[0] - 1)
    c = np.clip(((pts[:, 0] - t['lng0']) / t['step']).astype(int), 0, arr.shape[1] - 1)
    return arr[r, c]


def pack(g: dict, t: dict, release: str) -> dict:
    E, m = g['E'], len(g['E'])
    node = np.zeros((g['n'], 2))
    susc, river, river_m = np.zeros(m), np.full(m, -1, np.int8), np.zeros(m)
    pts, off = [], [0]
    for i, (u, v, _, _, _, _, _, fl, p) in enumerate(E):
        node[u], node[v] = p[0], p[-1]
        susc[i] = 0.0 if 'is_bridge' in fl else 1.0 if 'is_tunnel' in fl \
            else np.quantile(sample(t, t['susc'], p), 0.75)
        d = [float(sample(t, t['river_d'][k], p).min()) for k in sorted(t['river_d'])]
        k = int(np.argmin(d))
        if d[k] < 800 and 'is_bridge' not in fl:
            river[i], river_m[i] = k, d[k]
        q = np.round(p * 1e5).astype(np.int32)
        pts.append(q)
        off.append(off[-1] + len(q))
    P = np.concatenate(pts)
    dP = np.diff(P, axis=0, prepend=np.zeros((1, 2), np.int32))       # small deltas compress far better
    return {'node': np.round(node * 1e5).astype(np.int32),
            'u': np.array([e[0] for e in E], np.int32), 'v': np.array([e[1] for e in E], np.int32),
            'length_m': np.array([e[2] for e in E], np.float32),
            'cls': np.array([e[3] for e in E], np.int8), 'name': np.array([e[4] for e in E], np.int32),
            'fwd': np.array([e[5] for e in E]), 'back': np.array([e[6] for e in E]),
            'susc': np.round(susc * 255).astype(np.uint8), 'river': river, 'river_m': river_m.astype(np.int16),
            'geom': dP.astype(np.int32), 'geom_off': np.array(off, np.int32),
            'names': np.array(g['names'], dtype=np.str_), 'speed_kmh': np.array([SPEED[c] for c in CLASSES], np.float32),
            'release': np.array(release), 'bbox': np.array(BBOX)}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--cache', type=Path, default=Path(tempfile.gettempdir()) / 'trident_geo')
    ap.add_argument('--out', type=Path, default=OUT)
    a = ap.parse_args()
    a.cache.mkdir(parents=True, exist_ok=True)
    from pyarrow import fs as pafs
    proxy = {'proxy_options': os.environ['HTTPS_PROXY']} if os.environ.get('HTTPS_PROXY') else {}
    fs = pafs.S3FileSystem(anonymous=True, region='us-west-2', **proxy)
    release = latest_release(fs)
    print('Overture release', release)
    g = largest_component(edges(overture('segment', release, fs)))
    print(g['n'], 'junctions,', len(g['E']), 'road pieces')
    out = pack(g, terrain(overture('water', release, fs), a.cache), release)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(a.out, **out)
    print(a.out, a.out.stat().st_size // 1024, 'KB')


if __name__ == '__main__':
    main()
