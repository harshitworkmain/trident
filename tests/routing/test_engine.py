"""Rescue-route engine: a hand-made street grid for the rules, and the shipped Chennai map for sanity."""

import numpy as np
import pytest

from src.routing.engine import AVOID, Conditions, NoRoute, RoadGraph, load_destinations

STEP = 0.005           # ~550 m between junctions


def grid(susc=None, oneway=()):
    """Junctions 0-1-2 on top, 3-4-5 below; the short way 0 -> 2 is along the top."""
    node = np.array([[80.2 + STEP * (i % 3), 13.05 - STEP * (i // 3)] for i in range(6)])
    E = [(0, 1), (1, 2), (3, 4), (4, 5), (0, 3), (1, 4), (2, 5)]
    q = np.round(node * 1e5).astype(np.int32)
    pts = np.concatenate([np.stack([q[a], q[b]]) for a, b in E])
    m = len(E)
    return RoadGraph({
        'node': q, 'u': np.array([e[0] for e in E]), 'v': np.array([e[1] for e in E]),
        'length_m': np.full(m, 550.0), 'cls': np.zeros(m, np.int8), 'speed_kmh': np.array([30.0]),
        'name': np.arange(m), 'names': np.array([f'{a}-{b}' for a, b in E]),
        'fwd': np.ones(m, bool), 'back': np.array([e not in oneway for e in E]),
        'susc': np.array([(susc or {}).get(e, 0) for e in E], np.uint8),
        'river': np.full(m, -1, np.int8), 'river_m': np.zeros(m, np.int16),
        'geom': np.diff(pts, axis=0, prepend=np.zeros((1, 2), np.int32)), 'geom_off': np.arange(m + 1) * 2})


A, C = (13.05, 80.2), ('C', 13.05, 80.2 + 2 * STEP)


def go(g, cond, ends=(C,), prev=None, start=A):
    return g.route(g.network(g.risk(cond)), start, ends, prev)


def test_dry_route_is_the_short_one():
    name, r = go(grid(), Conditions())[0]
    assert name == 'C' and r.distance_m == 1100 and r.flooded_m == 0 and r.via == ['0-1', '1-2']
    assert r.points[0] == [13.05, 80.2] and r.points[-1] == [13.05, 80.21]


def test_wet_weather_moves_the_route_off_low_ground():
    g = grid(susc={(1, 2): 255})
    assert go(g, Conditions(wetness=0.0))[0][1].distance_m == 1100
    wet = go(g, Conditions(wetness=0.9))[0][1]
    assert wet.distance_m == 2200 and wet.flooded_m == 0 and '1-2' not in wet.via


def test_flood_report_moves_the_route():
    r = go(grid(), Conditions(reports=((13.05, 80.2 + 1.5 * STEP),)))[0][1]
    assert '1-2' not in r.via and r.flooded_m == 0


def test_flooded_road_is_used_and_reported_when_there_is_no_other():
    g = grid(susc={e: 255 for e in [(0, 1), (0, 3)]})
    r = go(g, Conditions(wetness=1.0))[0][1]
    assert r.flooded_m == 550 and r.minutes > 8


def test_one_way_is_respected():
    g = grid(oneway=[(0, 1)])                                   # 1 -> 0 is not allowed
    back = go(g, Conditions(), ends=(('A', *A),), start=(C[1], C[2]))[0][1]
    assert back.distance_m == 2200


def test_small_changes_do_not_flip_the_route():
    g = grid(susc={(1, 2): 20})
    first = go(g, Conditions())[0]
    kept = go(g, Conditions(wetness=0.5), prev=('C', first[1].edges))[0]
    np.testing.assert_array_equal(kept[1].edges, first[1].edges)


def test_far_from_any_road():
    with pytest.raises(NoRoute):
        go(grid(), Conditions(), start=(13.5, 80.2))


# ─── the shipped map ─────────────────────────────────────────────────────────

@pytest.fixture(scope='module')
def chennai():
    return RoadGraph.load()


def test_every_hospital_is_on_the_map_and_reachable(chennai):
    ends = load_destinations()
    out = go(chennai, Conditions(), ends, start=(13.012, 80.241))
    assert len(out) == len(ends) >= 20
    for _, r in out:
        assert r.gap_m < 200 and r.points and 1 < r.distance_m / (r.minutes * 1000 / 60) < 60


def test_wetter_means_more_roads_avoided_and_exit_follows(chennai):
    share = [(chennai.risk(Conditions(w)) >= AVOID).mean() for w in (0, 0.7, 1.0)]
    assert share[0] == 0 and share[0] < share[1] < share[2] < 0.5
    start, ends = (13.012, 80.241), load_destinations()                         # Kotturpuram, by the Adyar
    dry = go(chennai, Conditions(), ends, start=start)[0]
    flood = go(chennai, Conditions(0.9, (1.0, 1.0, 0.0)), ends, start=start)[0]
    # many streets here are on record as flooded, so no way is fully dry: the new one must be clearly drier
    road = dry[1].edges % chennai.m
    wet_risk = chennai.risk(Conditions(0.9, (1.0, 1.0, 0.0)))
    stayed = chennai.length[road][wet_risk[road] >= AVOID].sum()
    assert flood[1].points != dry[1].points and flood[1].flooded_m < 0.75 * stayed


def test_routes_to_match_single_routes():
    g = grid(susc={(1, 2): 255})
    net, starts = g.network(g.risk(Conditions(wetness=0.9))), [('a', 13.05, 80.2), ('b', 13.045, 80.205), ('far', 12.0, 79.0)]
    found = dict(g.routes_to(net, starts, C[1:]))
    assert set(found) == {'a', 'b'}
    for name, lat, lng in starts[:2]:
        one = g.route(net, (lat, lng), [C])[0][1]
        assert found[name].cost == pytest.approx(one.cost) and found[name].minutes == pytest.approx(one.minutes)


def test_streets_on_record_as_flooded_are_avoided_when_wet():
    g = grid()
    top = [[80.2 + STEP, 13.05], [80.2 + 2 * STEP, 13.05]]
    g.add_flood_record([top])
    assert g.past_flood.sum() == 1 and g.terrain.max() == 0
    assert go(g, Conditions(wetness=0.2))[0][1].distance_m == 1100
    assert go(g, Conditions(wetness=0.9))[0][1].distance_m == 2200


def test_shipped_flood_record_marks_a_plausible_share():
    g = RoadGraph.load()
    km = g.length[g.past_flood].sum() / 1000
    assert 400 < km < 1200 and (g.susc >= g.terrain).all()
