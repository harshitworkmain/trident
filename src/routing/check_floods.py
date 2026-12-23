"""Does the road flood index pick out streets that really flooded?

    python -m src.routing.check_floods            # compare with the record in data/geo
    python -m src.routing.check_floods --build X  # make that record from the original geojson X

Record: streets volunteers marked as flooded in the December 2015 floods, snapshot of 2 December 2015, from
github.com/osm-in/flood-map (MIT licence; street geometry (c) OpenStreetMap contributors, ODbL).
An unmarked street is not a dry street: volunteers marked what they knew about. So this can show that the index finds
marked streets better than others, or that it does not; it cannot give a true false-alarm rate.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from .engine import AVOID, FLOODED_PATH, Conditions, RoadGraph

CITY = (80.15, 12.88, 80.30, 13.15)            # where most marks are


def build(src: Path) -> None:
    lines = []
    for f in json.loads(src.read_text(encoding='utf-8'))['features']:
        g = f['geometry']
        if not f['properties'].get('is_flooded'):
            continue
        for line in ([g['coordinates']] if g['type'] == 'LineString' else g['coordinates']):
            if all(80.0 < x < 80.4 and 12.7 < y < 13.4 for x, y in line):       # a few marks are in other countries
                lines.append([[round(x, 5), round(y, 5)] for x, y in line])
    FLOODED_PATH.write_text(json.dumps({
        'source': 'https://github.com/osm-in/flood-map', 'licence': 'MIT; streets (c) OpenStreetMap contributors (ODbL)',
        'date': '2015-12-02', 'lines': lines}, separators=(',', ':')), encoding='utf-8')
    print(f'{len(lines)} streets -> {FLOODED_PATH}')


def auroc(score: np.ndarray, y: np.ndarray) -> float:
    from scipy.stats import rankdata
    r, n1 = rankdata(score), int(y.sum())
    return float((r[y].sum() - n1 * (n1 + 1) / 2) / (n1 * (len(y) - n1)))


def check(g: RoadGraph) -> dict:
    x, y = g.mid.T
    box = (x > CITY[0]) & (y > CITY[1]) & (x < CITY[2]) & (y < CITY[3])
    marked, km = g.past_flood[box], g.length[box] / 1000
    susc, g.susc = g.susc, g.terrain                          # the index as it was before it knew the record
    try:
        flagged = g.risk(Conditions(1.0, (1.0, 1.0, 1.0)))[box] >= AVOID
    finally:
        g.susc = susc
    return {'roads': int(box.sum()), 'marked': int(marked.sum()), 'marked_km': round(float(km[marked].sum())),
            'auroc_terrain': round(auroc(g.terrain[box], marked), 3),
            'auroc_river_closeness': round(auroc(-g.river_m[box], marked), 3),
            'flagged_share_of_marked_km': round(float(km[marked & flagged].sum() / km[marked].sum()), 3),
            'flagged_share_of_other_km': round(float(km[~marked & flagged].sum() / km[~marked].sum()), 3)}


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--build', type=Path)
    a = ap.parse_args()
    if a.build:
        build(a.build)
    for k, v in check(RoadGraph.load()).items():
        print(f'{k}: {v}')
