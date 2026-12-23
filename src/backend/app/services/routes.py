"""Rescue routes that follow the weather: team -> caller (approach) and caller -> hospital (exit).

Every 30 s the job checks the open requests. A route is recomputed when something it depends on changed:
the live weather, river discharge, a new flood report nearby, the caller's position, the team or the status.
When the path itself changes, the console is told at once, with the reason.

Road conditions are estimates from terrain, rain and reports (src/routing), not observed closures.
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta
from statistics import median
from typing import Dict, List, Optional, Tuple

import numpy as np
from sqlalchemy import select

from ..db import iso, read_session, utcnow, write_tx
from ..errors import AppError, NotFound, Unavailable
from ..models import SOSEvent, SOSRequest, Team
from ..realtime import HUB
from . import public_data
from .weather import WEATHER

logger = logging.getLogger('trident.routes')
ACTIVE = ('pending', 'triaged', 'assigned', 'en_route', 'on_scene')
FLOOD_TYPES = ('flood', 'tsunami', 'dam-breach', 'water-level-rising')
REPORT_WINDOW = timedelta(hours=12)       # an unresolved flood SOS marks its street for this long
RIVER_MAX_AGE = timedelta(hours=24)
RIVER_FLOW_M3S = [20, 100]                # below the first a rise is ignored, above the second it counts fully
MAX_ACTIVE = 100
BUDGET_S = 20                             # per run; the rest continues at the next one
PRECAUTION = 0.5                          # wetness assumed when there is no current weather


def _scale(x: Optional[float], xs: List[float], ys: List[float]) -> float:
    return 0.0 if x is None else float(np.interp(x, xs, ys))


def wetness() -> Tuple[float, List[str]]:
    """0 (dry) .. 1 (extreme) from the live forecast: soaked ground, and rain over 24 h against the IMD classes
    (moderate 15.6, heavy 64.5, very heavy 115.6, extremely heavy 204.5 mm)."""
    w = (WEATHER.forecast or {}).get('wetness')
    if not w or WEATHER.stale():
        return PRECAUTION, ['No current weather data: flood-prone roads avoided as a precaution']
    return wetness_view(w)


def wetness_view(w: dict) -> Tuple[float, List[str]]:
    """The scale behind `wetness`, for any forecast's wetness block (also used by the flood replay)."""
    watch, warn = w['api_watch_mm'], w['api_warning_mm']
    ground = _scale(w['api_mm'], [0.5 * watch, watch, warn, 1.5 * warn], [0, 0.5, 0.8, 1])
    rain = _scale(w['rain_24h_mm'], [15.6, 64.5, 115.6, 204.5], [0, 0.5, 0.8, 1])
    why = []
    if rain >= 0.1:
        why.append(f"Up to {w['rain_24h_mm']:.0f} mm rain in 24 h, including the next {w['hours_ahead']} h")
    if ground >= 0.1:
        why.append(f"Ground already wet: {w['api_mm']:.0f} mm on the 7-day index (watch level {watch:.0f})")
    return max(ground, rain), why


def river_levels() -> Tuple[Tuple[float, ...], List[str]]:
    """0..1 per river: today's (or tomorrow's) discharge against its own last 30 days. Low flows are ignored: these
    rivers often run below 1 m3/s, where doubling means nothing."""
    data = public_data.rivers()
    by_name = {r['name']: r for r in data['items']}
    if data['fetched_at'] and utcnow() - datetime.fromisoformat(data['fetched_at'].rstrip('Z')) > RIVER_MAX_AGE:
        by_name = {}
    return river_view(by_name)


def river_view(by_name: Dict[str, dict]) -> Tuple[Tuple[float, ...], List[str]]:
    out, why = [], []
    for name, _, _ in public_data.RIVERS:
        r = by_name.get(name)
        past = [h['discharge_m3s'] for h in (r or {}).get('history', []) if h['discharge_m3s'] is not None]
        ahead = [h['discharge_m3s'] for h in (r or {}).get('forecast', [])[:1] if h['discharge_m3s'] is not None]
        base = median(past) if past else 0
        flow = max([past[-1]] + ahead) if past else 0.0
        ratio = flow / base if base > 0 else 0.0
        out.append(round(_scale(ratio, [1.3, 2, 4], [0, 0.5, 1]) * _scale(flow, RIVER_FLOW_M3S, [0, 1]), 2))
        if out[-1] > 0:
            why.append(f'{name} river at {ratio:.1f}x its 30-day level')
    return tuple(out), why


class _Router:
    """The road graph (loaded once, on first use) and the latest route of each open request."""

    def __init__(self):
        self.graph = None
        self.error: Optional[str] = None
        self.lock = threading.Lock()
        self.cache: Dict[str, dict] = {}        # ref -> {'sig', 'out', 'legs': {leg: (end name, edges)}}
        self._net: tuple = (None, None)         # (conditions, graph weighted for them)

    def load(self):
        if self.graph is None and self.error is None:
            try:
                from src.routing.engine import RoadGraph, load_destinations
                self.graph, self.hospitals = RoadGraph.load(), load_destinations()
            except Exception as e:
                self.error = f'{type(e).__name__}: {e}'
                logger.warning('road map unavailable: %s', self.error)
        if self.graph is None:
            raise Unavailable('The road map is not available', {'reason': self.error})
        return self.graph

    def network(self, conditions):
        if self._net[0] != conditions:
            self._net = (conditions, self.graph.network(self.graph.risk(conditions)))
        return self._net[1]


ROUTER = _Router()


def _conditions(s):
    """(Conditions, reasons) shared by every route computed now."""
    from src.routing.engine import Conditions
    wet, why = wetness()
    rivers, why_r = river_levels()
    rows = s.execute(select(SOSRequest.latitude, SOSRequest.longitude).where(
        SOSRequest.status.in_(ACTIVE), SOSRequest.emergency_type.in_(FLOOD_TYPES), SOSRequest.latitude.isnot(None),
        SOSRequest.longitude.isnot(None), SOSRequest.created_at >= utcnow() - REPORT_WINDOW)).all()
    reports = tuple(sorted({(round(a, 4), round(b, 4)) for a, b in rows}))
    if reports:
        why_r.append(f"{len(reports)} open flood report{'s' if len(reports) > 1 else ''} on the map")
    return Conditions(round(wet, 2), rivers, reports), why + why_r


def _leg(name: str, r) -> dict:
    return {'to': name, 'distance_m': round(r.distance_m), 'minutes': round(r.minutes, 1),
            'flooded_m': round(r.flooded_m), 'via': r.via, 'gap_m': round(r.gap_m), 'points': r.points}


def _compute(r: SOSRequest, team: Optional[Team], cond, why: List[str]) -> dict:
    """Build or reuse the routes of one request. Called with ROUTER.lock held."""
    from src.routing.engine import NoRoute
    base = (team.latitude, team.longitude) if team and None not in (team.latitude, team.longitude) else None
    approach = base is not None and r.status in ('assigned', 'en_route')
    sig = (cond, r.latitude, r.longitude, base if approach else None)
    old = ROUTER.cache.get(r.reference_id)
    if old and old['sig'] == sig:
        return old
    g, net = ROUTER.graph, ROUTER.network(cond)
    here, legs, out_legs, alternatives = (r.latitude, r.longitude), {}, {}, []
    prev = old['legs'] if old else {}
    try:
        if approach:
            _, leg = g.route(net, base, [('caller', *here)], prev.get('approach'))[0]
            legs['approach'], out_legs['approach'] = ('caller', leg.edges), _leg(r.reference_id, leg)
        ranked = g.route(net, here, ROUTER.hospitals, prev.get('exit'))
    except NoRoute as e:
        raise AppError(f'No road route: {e}', status=422, code='no_route')
    name, leg = ranked[0]
    legs['exit'], out_legs['exit'] = (name, leg.edges), _leg(name, leg)
    alternatives = [{k: v for k, v in _leg(n, x).items() if k != 'points'} for n, x in ranked[1:3]]

    moved = [k for k in legs if k in prev and (prev[k][0] != legs[k][0] or not np.array_equal(prev[k][1], legs[k][1]))]
    now = iso(utcnow())
    out = {'reference_id': r.reference_id, 'computed_at': now, 'weather_live': not WEATHER.stale(),
           'weather_observed_at': (WEATHER.current or {}).get('observed_at'), 'wetness': cond.wetness,
           'reasons': why, 'approach': out_legs.get('approach'), 'exit': out_legs['exit'],
           'alternatives': alternatives, 'changed_at': now if moved else (old or {}).get('out', {}).get('changed_at'),
           'changed_legs': moved,
           'attribution': '© OpenStreetMap contributors, Overture Maps; terrain Copernicus DEM; '
                          'weather Open-Meteo.com (CC BY 4.0)'}
    entry = {'sig': sig, 'out': out, 'legs': legs, 'moved': moved}
    ROUTER.cache[r.reference_id] = entry
    return entry


def warm_up() -> None:
    with ROUTER.lock:
        try:
            ROUTER.load()
        except Unavailable:
            pass


def team_times(s, r: SOSRequest, teams: List[Team]) -> Dict[int, dict]:
    """Driving time of each team from its base to the caller on the current roads. Empty when it cannot be known
    (no position, off the map, no road map): the caller then falls back to straight lines."""
    from src.routing.engine import NoRoute
    starts = [(t.id, t.latitude, t.longitude) for t in teams if None not in (t.latitude, t.longitude)]
    if None in (r.latitude, r.longitude) or not starts:
        return {}
    cond, _ = _conditions(s)
    with ROUTER.lock:
        try:
            g = ROUTER.load()
            found = g.routes_to(ROUTER.network(cond), starts, (r.latitude, r.longitude))
        except (NoRoute, Unavailable):
            return {}
    return {i: {'minutes': round(x.minutes, 1), 'distance_m': round(x.distance_m), 'flooded_m': round(x.flooded_m)}
            for i, x in found}


def team_options(ref: str) -> List[dict]:
    """For the dispatcher choosing by hand: every team's driving time to this caller, quickest first."""
    with read_session() as s:
        r = s.scalar(select(SOSRequest).where(SOSRequest.reference_id == ref))
        if r is None:
            raise NotFound(f'SOS {ref} not found')
        times = team_times(s, r, s.scalars(select(Team)).all())
    return sorted(({'team_id': i, **t} for i, t in times.items()), key=lambda t: t['minutes'])


def approach_minutes(r: SOSRequest) -> Optional[float]:
    """Driving time of the assigned team if its route is already known. Never computes one."""
    entry = ROUTER.cache.get(r.reference_id)
    if entry is None or r.team is None or r.status not in ('assigned', 'en_route'):
        return None
    if entry['sig'][1:] != (r.latitude, r.longitude, (r.team.latitude, r.team.longitude)):
        return None                                             # the team or the position changed since
    return entry['out']['approach']['minutes']


def for_sos(ref: str) -> dict:
    with read_session() as s:
        r = s.scalar(select(SOSRequest).where(SOSRequest.reference_id == ref))
        if r is None:
            raise NotFound(f'SOS {ref} not found')
        if r.latitude is None or r.longitude is None:
            raise AppError('The caller did not share a location', status=422, code='no_location')
        if r.status not in ACTIVE:
            raise AppError('This request is closed', status=422, code='closed')
        with ROUTER.lock:
            ROUTER.load()
            cond, why = _conditions(s)
            return {**_compute(r, r.team, cond, why)['out'], 'checked_at': iso(utcnow())}


def refresh_active() -> int:
    """Scheduled: recompute what changed and announce new paths. Returns how many paths changed."""
    changed = []
    with read_session() as s:
        rows = s.scalars(select(SOSRequest).where(
            SOSRequest.status.in_(ACTIVE), SOSRequest.latitude.isnot(None), SOSRequest.longitude.isnot(None))
            .order_by(SOSRequest.priority, SOSRequest.created_at).limit(MAX_ACTIVE)).all()
        if rows:
            with ROUTER.lock:
                ROUTER.load()
            cond, why = _conditions(s)
        for ref in set(ROUTER.cache) - {r.reference_id for r in rows}:
            ROUTER.cache.pop(ref, None)
        t0 = time.monotonic()
        for r in rows:                                          # most urgent first
            if time.monotonic() - t0 > BUDGET_S:
                break
            with ROUTER.lock:                                   # per request, so the console is never kept waiting
                before = ROUTER.cache.get(r.reference_id)
                try:
                    entry = _compute(r, r.team, cond, why)
                except AppError:
                    continue                                    # off the map: the request page says so
            if entry is not before and before is not None and entry['moved']:
                changed.append((r.id, entry['out']))
    for sos_id, out in changed:
        leg = out['exit']
        what = f"exit now to {leg['to']}" if 'exit' in out['changed_legs'] else 'new way in for the team'
        with write_tx() as s:
            s.add(SOSEvent(sos_id=sos_id, kind='note', actor='routing',
                           text=f"Route updated: {what}. " + '; '.join(out['reasons'][:3])))
        HUB.publish('sos', {'event': 'route', 'reference_id': out['reference_id'], 'computed_at': out['computed_at']})
    return len(changed)
