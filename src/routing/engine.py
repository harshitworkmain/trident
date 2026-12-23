"""Flood-aware shortest routes on the prebuilt Chennai road graph (data/geo/chennai_roads.npz).

    g = RoadGraph.load()
    net = g.network(g.risk(Conditions(wetness=0.6, rivers=(0.2, 0, 0), reports=((13.01, 80.24),))))
    name, route = g.route(net, (13.0067, 80.2575), [('Hospital', 13.03, 80.25)])[0]

risk per road = max(susceptibility x wetness now, river closeness x river rise, closeness to a flood report).
Roads at or above AVOID are used only when there is no reasonable way round, and are reported as such.
Susceptibility comes from the terrain, and from the streets volunteers marked as flooded in December 2015
(`FLOODED_PATH`): the terrain index alone does not tell those streets from others (src/routing/check_floods.py).
The scales are engineering judgement, not a calibrated flood model. numpy + scipy only.
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
GRAPH_PATH = ROOT / 'data' / 'geo' / 'chennai_roads.npz'
FLOODED_PATH = ROOT / 'data' / 'geo' / 'flooded_streets_2015.json'
DESTINATIONS_PATH = Path(__file__).with_name('destinations.csv')

AVOID = 0.6               # risk at which a road counts as probably flooded
AVOID_COST = 20.0         # such a road costs as much as one 20 times as long
RISK_COST = 4.0           # below that, cost grows smoothly: x (1 + 4 risk)
FLOODED_KMH = 4.0         # assumed progress along a flooded stretch
REPORT_RADIUS_M = 200.0   # a flood SOS marks the roads around it
RIVER_REACH_M = 300.0
MAX_SNAP_M = 1500.0       # further than this from any road: no route
PAST_FLOOD = 0.75         # susceptibility of a street that is on record as flooded: avoided from wetness 0.8
KEEP_IF_WITHIN = 0.9      # keep the previous route unless a new one costs under 90 % of it (no flip-flopping)

LatLng = Tuple[float, float]


class NoRoute(Exception):
    pass


@dataclass(frozen=True)
class Conditions:
    wetness: float = 0.0                          # 0 dry .. 1 extreme
    rivers: Tuple[float, ...] = ()                # 0..1 per river, order of public_data.RIVERS
    reports: Tuple[LatLng, ...] = ()              # places where flooding was reported


@dataclass
class Route:
    edges: np.ndarray             # directed edge ids, in order
    cost: float
    distance_m: float
    minutes: float
    flooded_m: float              # length on roads at or above AVOID
    points: List[List[float]]     # [[lat, lng], ...]
    via: List[str]                # main road names, in order
    gap_m: float                  # start/end distance to the nearest mapped road


@dataclass
class Network:
    risk: np.ndarray
    cost: np.ndarray
    best: np.ndarray              # directed edge used for each junction pair
    pairs: np.ndarray             # sorted src * n + dst of those edges
    matrix: object                # scipy CSR


def load_destinations(path: Path = DESTINATIONS_PATH) -> List[Tuple[str, float, float]]:
    with open(path, encoding='utf-8') as f:
        return [(r['name'], float(r['lat']), float(r['lng'])) for r in csv.DictReader(f)]


class RoadGraph:
    def __init__(self, d: dict):
        from scipy.spatial import cKDTree
        self.node = d['node'] / 1e5                                  # lng, lat
        self.geom = np.cumsum(d['geom'], axis=0) / 1e5
        self.geom_off, self.names, self.name = d['geom_off'], d['names'], d['name']
        self.susc, self.river, self.river_m = d['susc'] / 255.0, d['river'], d['river_m'].astype(float)
        self.length = d['length_m'].astype(float)
        self.kmh = d['speed_kmh'][d['cls']].astype(float)
        self.release = str(d['release']) if 'release' in d else ''
        # Directed edges: road i forwards is i, backwards is i + m.
        self.m = m = len(self.length)
        ids = np.concatenate([np.flatnonzero(d['fwd']), np.flatnonzero(d['back']) + m])
        road, rev = ids % m, ids >= m
        self.src = np.where(rev, d['v'][road], d['u'][road]).astype(np.int64)
        self.dst = np.where(rev, d['u'][road], d['v'][road]).astype(np.int64)
        self.ids = ids
        self.n = len(self.node)
        self.lat0 = float(self.node[:, 1].mean())
        self.mid = (self.node[d['u']] + self.node[d['v']]) / 2
        self.tree, self.mid_tree = cKDTree(self._xy(self.node)), cKDTree(self._xy(self.mid))
        self.pair = self.src * self.n + self.dst
        self.order = np.argsort(self.pair, kind='stable')                  # edges grouped by junction pair
        self.first = np.flatnonzero(np.concatenate([[True], np.diff(self.pair[self.order]) > 0]))
        self.group = np.repeat(np.arange(len(self.first)), np.diff(np.append(self.first, len(self.order))))
        self.terrain, self.past_flood = self.susc, np.zeros(m, bool)       # `terrain`: without the flood record

    @classmethod
    def load(cls, path: Path = GRAPH_PATH) -> 'RoadGraph':
        with np.load(path, allow_pickle=False) as z:
            g = cls({k: z[k] for k in z.files})
        if FLOODED_PATH.exists():
            g.add_flood_record(json.loads(FLOODED_PATH.read_text(encoding='utf-8'))['lines'])
        return g

    def add_flood_record(self, lines: List[List[List[float]]]) -> None:
        """Raise the susceptibility of the roads that lie along these [[lng, lat], ...] lines."""
        from scipy.spatial import cKDTree
        pts = []
        for line in lines:
            p = self._xy(np.array(line))
            for a, b in zip(p[:-1], p[1:]):
                pts.append(np.linspace(a, b, max(2, int(np.hypot(*(b - a)) // 10) + 1)))
        tree = cKDTree(np.concatenate(pts))
        ends = tree.query(self._xy(self.node), distance_upper_bound=26)[0]
        u, v = np.zeros(self.m, np.int64), np.zeros(self.m, np.int64)
        u[self.ids % self.m], v[self.ids % self.m] = self.src, self.dst
        self.past_flood = ((tree.query(self._xy(self.mid), distance_upper_bound=16)[0] <= 15)
                           & (ends[u] <= 25) & (ends[v] <= 25))
        self.susc = np.where(self.past_flood, np.maximum(self.terrain, PAST_FLOOD), self.terrain)

    def _xy(self, lnglat: np.ndarray) -> np.ndarray:
        return np.asarray(lnglat) * [111_320 * np.cos(np.radians(self.lat0)), 110_574]

    def snap(self, p: LatLng) -> Tuple[int, float]:
        d, i = self.tree.query(self._xy(np.array([p[1], p[0]])))
        if d > MAX_SNAP_M:
            raise NoRoute(f'{d / 1000:.1f} km from the nearest mapped road')
        return int(i), float(d)

    # ─── live risk ───────────────────────────────────────────────────────────

    def risk(self, c: Conditions) -> np.ndarray:
        r = self.susc * float(np.clip(c.wetness, 0, 1))
        for k, level in enumerate(c.rivers):
            near = self.river == k
            r[near] = np.maximum(r[near], np.clip(level, 0, 1) * np.exp(-self.river_m[near] / RIVER_REACH_M))
        for lat, lng in c.reports:
            at = self._xy(np.array([lng, lat]))
            idx = np.array(self.mid_tree.query_ball_point(at, 2 * REPORT_RADIUS_M), dtype=int)
            if len(idx):
                d = np.hypot(*(self._xy(self.mid[idx]) - at).T)
                r[idx] = np.maximum(r[idx], np.where(d <= REPORT_RADIUS_M, 0.9, 0.4))
        return r

    def _minutes(self, risk: np.ndarray) -> np.ndarray:
        kmh = np.where(risk >= AVOID, FLOODED_KMH, self.kmh / (1 + 2 * risk))
        return self.length / (kmh * 1000 / 60)

    def _cost(self, risk: np.ndarray) -> np.ndarray:
        return self.length / (self.kmh * 1000 / 60) * np.where(risk >= AVOID, AVOID_COST, 1 + RISK_COST * risk)

    # ─── routes ──────────────────────────────────────────────────────────────

    def network(self, risk: np.ndarray) -> 'Network':
        """The graph weighted for these conditions. Build once per change of conditions, reuse for every route."""
        from scipy.sparse import csr_matrix
        cost = self._cost(risk)
        w = cost[self.ids % self.m]
        low = np.minimum.reduceat(w[self.order], self.first)               # parallel roads: the cheapest per junction pair
        at = np.flatnonzero(w[self.order] == low[self.group])
        best = self.order[at[np.unique(self.group[at], return_index=True)[1]]]      # sorted by pair
        mat = csr_matrix((w[best], (self.src[best], self.dst[best])), shape=(self.n, self.n))
        return Network(risk, cost, best, self.pair[best], mat)

    def route(self, net: 'Network', start: LatLng, ends: Sequence[Tuple[str, float, float]],
              previous: Optional[Tuple[str, np.ndarray]] = None) -> List[Tuple[str, Route]]:
        """Routes from `start` to every reachable end, cheapest first. `previous` = (end name, edges) is kept
        first while it is still nearly as good."""
        from scipy.sparse.csgraph import dijkstra
        risk, cost = net.risk, net.cost
        s, gap_s = self.snap(start)
        dist, pred = dijkstra(net.matrix, indices=s, return_predecessors=True)
        out = []
        for name, lat, lng in ends:
            try:
                e, gap_e = self.snap((lat, lng))
            except NoRoute:
                continue
            if not np.isfinite(dist[e]):
                continue
            nodes = [e]
            while nodes[-1] != s:
                nodes.append(int(pred[nodes[-1]]))
            nodes = np.array(nodes[::-1])
            pairs = nodes[:-1] * self.n + nodes[1:]
            edges = self.ids[net.best[np.searchsorted(net.pairs, pairs)]]
            if previous is not None and previous[0] == name and len(previous[1]):
                edges = self._sticky(cost, previous[1], edges, s, e)
            out.append((name, self._describe(edges, cost, risk, gap_s + gap_e)))
        if not out:
            raise NoRoute('no destination can be reached by road')
        out.sort(key=lambda x: x[1].cost)
        if previous is not None:
            old = next((x for x in out if x[0] == previous[0]), None)
            if old and out[0][1].cost > KEEP_IF_WITHIN * old[1].cost:
                out.remove(old)
                out.insert(0, old)
        return out

    def routes_to(self, net: 'Network', starts: Sequence[Tuple[object, float, float]],
                  end: LatLng) -> List[Tuple[object, Route]]:
        """Routes from several starts to one end (teams to a caller), cheapest first: one search from the end."""
        from scipy.sparse.csgraph import dijkstra
        e, gap_e = self.snap(end)
        dist, nxt = dijkstra(net.matrix.T.tocsr(), indices=e, return_predecessors=True)
        out = []
        for name, lat, lng in starts:
            try:
                s, gap_s = self.snap((lat, lng))
            except NoRoute:
                continue
            if not np.isfinite(dist[s]):
                continue
            nodes = [s]
            while nodes[-1] != e:
                nodes.append(int(nxt[nodes[-1]]))
            nodes = np.array(nodes)
            edges = self.ids[net.best[np.searchsorted(net.pairs, nodes[:-1] * self.n + nodes[1:])]]
            out.append((name, self._describe(edges, net.cost, net.risk, gap_s + gap_e)))
        return sorted(out, key=lambda x: x[1].cost)

    def _ends(self, edge: int) -> Tuple[int, int]:
        k = int(np.searchsorted(self.ids, edge))              # ids are sorted by construction
        return int(self.src[k]), int(self.dst[k])

    def _sticky(self, cost, old: np.ndarray, new: np.ndarray, s: int, e: int) -> np.ndarray:
        if self._ends(old[0])[0] != s or self._ends(old[-1])[1] != e:
            return new                                        # the request or the base moved
        return old if cost[new % self.m].sum() > KEEP_IF_WITHIN * cost[old % self.m].sum() else new

    def _describe(self, edges: np.ndarray, cost, risk, gap: float) -> Route:
        road = edges % self.m
        pts: List[List[float]] = []
        for e, i in zip(edges, road):
            p = self.geom[self.geom_off[i]:self.geom_off[i + 1]]
            p = p[::-1] if e >= self.m else p
            pts += [[round(float(y), 5), round(float(x), 5)] for x, y in (p if not pts else p[1:])]
        by_name: dict = {}
        for i in road:
            nm = str(self.names[self.name[i]])
            if nm:
                by_name[nm] = by_name.get(nm, 0.0) + self.length[i]
        main = set(sorted(by_name, key=by_name.get, reverse=True)[:4])
        return Route(edges=edges, cost=float(cost[road].sum()), distance_m=float(self.length[road].sum()),
                     minutes=float(self._minutes(risk)[road].sum()),
                     flooded_m=float(self.length[road][risk[road] >= AVOID].sum()), points=pts,
                     via=[nm for nm in by_name if nm in main], gap_m=gap)
