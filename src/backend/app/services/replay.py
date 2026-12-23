"""Flood replay: past Chennai floods put through the same models and rules the live console uses.

Real      hourly weather (Open-Meteo archive: ERA5 for 2015, ECMWF IFS for 2021 and 2023) and river discharge (GloFAS) of the chosen flood, stored in data/floods.
Computed  now, from only the records up to the chosen hour: the 48 h forecast, hazards, road flooding, rescue
          routes, triage scores and team choice.
Recorded  the wearable readings: public recordings of hospital patients and study volunteers that no served model
          was trained on (tools/recordings.py), assessed now by the live models. Nobody in them was in a flood.
Simulated the callers and the teams. They ask for help in neighbourhoods the press reported as flooded, when the
          recorded rain has made the ground wet enough. A device is given to a caller; the two are not one person.

Nothing here reads or writes the live database, so a replay can never touch a real request.
The forecast model was trained on data that includes these floods: a good forecast here is not
evidence of accuracy. The model card's backtest is.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
from collections import OrderedDict
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

from ..config import PROJECT_ROOT
from ..errors import AppError, NotFound, Unavailable
from ..seed import TEAMS
from ..tools import recordings
from . import dispatch, triage
from .public_data import RIVERS
from .routes import ROUTER, _leg, river_view, wetness_view
from .telemetry import NOT_ALARMING, RUNTIMES
from .weather import WEATHER

logger = logging.getLogger('trident.replay')
DATA_DIR: Path = PROJECT_ROOT / 'data' / 'floods'
CACHE_DIR: Path = PROJECT_ROOT / 'data' / 'processed' / 'replay'
IST = timezone(timedelta(hours=5, minutes=30))
HISTORY_H = 912                       # 8 days for the model, 28 for the live calibration, 48 h of targets
ACTIVE = ('pending', 'assigned', 'en_route', 'on_scene')
DISPATCHER_H = 1                      # P3 to P5 wait this long: live, a person assigns those
GET_READY_MIN, AT_SCENE_H = 15, 3      # a team leaves 15 min after it is assigned and works 3 h at the scene
REARM_BELOW = 0.3                     # drained ground: the next wet spell brings new calls
NEXT_CALL_H = (14, 2)                 # while it stays wet, the next household nearby calls 14 h (+2 h per caller) later
FRAME_CACHE = 200
FRAME_PERIOD_S = 1.5
SERIES_STEPS, HOUR_STEPS = 80, 30     # readings drawn: the last 2 minutes; the next hour shows 45 s further on
AFTER_FALL_STEPS = 25
TRACK_STEPS = 320                     # 8 minutes of a recording are enough for that
SHOWN = (('bpm', 'ppg_bpm', 0), ('spo2', 'ppg_spo2', 0), ('temp_skin_c', 'temp_skin_c', 1), ('eda_us', 'eda_us', 2),
         ('acc_max_g', 'imu_acc_max_g', 1))

# `start` and `end` are days in India. Areas: see `sources`.
EVENTS = [
    {'id': '2015', 'title': 'November and December 2015 floods', 'start': '2015-11-14', 'end': '2015-12-06',
     'focus': '2015-11-30',
     'note': 'The archive records far less rain on 1 December 2015 than city gauges did, and Trident does not model the '
             'water released from Chembarambakkam lake. The real flood was worse than this replay shows.',
     'sources': [{'title': 'India Water Portal', 'url': 'https://www.indiawaterportal.org/governance-and-policy/governance/braving-deluge-chennais-worst-december'},
                 {'title': 'DT Next', 'url': 'https://www.dtnext.in/city/2019/10/18/state-fails-to-floodproof-vulnerable-areas'}],
     'areas': ['Velachery', 'Vyasarpadi', 'Mudichur Road', 'Saidapet', 'Kotturpuram', 'Pallikaranai', 'T. Nagar']},
    {'id': '2021', 'title': 'November 2021 floods', 'start': '2021-11-05', 'end': '2021-11-14', 'note': None,
     'sources': [{'title': 'The News Minute', 'url': 'https://www.thenewsminute.com/tamil-nadu/t-nagar-alwarpet-more-chennai-flood-map-shows-how-many-areas-were-unusually-flooded-157901'}],
     'areas': ['Velachery', 'T. Nagar', 'Ashok Nagar', 'Egmore', 'Alwarpet', 'Kodambakkam', 'Teynampet']},
    {'id': '2023', 'title': 'Cyclone Michaung, December 2023', 'start': '2023-12-01', 'end': '2023-12-07', 'note': None,
     'sources': [{'title': 'Deccan Herald', 'url': 'https://www.deccanherald.com/india/tamil-nadu/floating-cars-submerged-localities-chennai-battles-floods-in-the-wake-of-cyclone-michuang-2796547'},
                 {'title': 'Citizen Matters', 'url': 'https://citizenmatters.in/devastation-storm-chennai-cyclone-michaung-monsoon-flooding/'}],
     'areas': ['Velachery', 'Pallikaranai', 'Mudichur Road', 'Perungudi', 'Madipakkam', 'Taramani', 'Perungalathur']},
]
# Approximate neighbourhood centres; two callers per area stand a few hundred metres apart.
AREAS = {'Velachery': (12.9755, 80.2207), 'Vyasarpadi': (13.1185, 80.2590), 'Mudichur Road': (12.9150, 80.0950),
         'Saidapet': (13.0235, 80.2235), 'Kotturpuram': (13.0175, 80.2425), 'Pallikaranai': (12.9375, 80.2145),
         'T. Nagar': (13.0405, 80.2337), 'Ashok Nagar': (13.0370, 80.2120), 'Egmore': (13.0780, 80.2600),
         'Kodambakkam': (13.0510, 80.2240), 'Alwarpet': (13.0335, 80.2520), 'Teynampet': (13.0430, 80.2480), 'Perungudi': (12.9650, 80.2420),
         'Madipakkam': (12.9620, 80.1980), 'Taramani': (12.9860, 80.2400), 'Perungalathur': (12.9050, 80.0960)}
OFFSETS = ((0.0, 0.0), (0.0040, 0.0035))
# Invented callers, given to the areas in order: (wetness that makes them call, request, wearable)
CALLERS = [
    (0.35, {'people_to_rescue': 2, 'vulnerabilities': {'elderly': True}, 'age': 74}, 'oximeter'),
    (0.40, {'people_to_rescue': 4, 'vulnerabilities': {'children': True}}, None),
    (0.45, {'people_to_rescue': 1, 'people_injured': 1}, 'watch'),
    (0.50, {'people_to_rescue': 6, 'water_availability': 'critical'}, None),
    (0.55, {'people_to_rescue': 3, 'vulnerabilities': {'pregnant': True}, 'food_availability': 'limited'}, 'band'),
    (0.60, {'people_to_rescue': 2, 'emergency_type': 'medical', 'vulnerabilities': {'medical': True}}, 'strap'),
    (0.65, {'people_to_rescue': 5, 'people_injured': 2}, None),
    (0.70, {'people_to_rescue': 8, 'vulnerabilities': {'children': True, 'elderly': True}, 'water_availability': 'none'}, None),
    (0.75, {'people_to_rescue': 2, 'vulnerabilities': {'disabled': True}}, 'watch'),
    (0.80, {'people_to_rescue': 3, 'water_availability': 'critical', 'food_availability': 'critical'}, None),
    (0.84, {'people_to_rescue': 7, 'people_injured': 1, 'vulnerabilities': {'elderly': True}}, None),
    (0.88, {'people_to_rescue': 1, 'emergency_type': 'medical', 'people_injured': 1, 'age': 81}, 'oximeter'),
    (0.92, {'people_to_rescue': 4, 'vulnerabilities': {'children': True}, 'water_availability': 'none'}, None),
    (0.96, {'people_to_rescue': 10, 'people_injured': 3}, None),
]


def _iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


# ─── records ─────────────────────────────────────────────────────────────────

def _event(event_id: str) -> dict:
    e = next((x for x in EVENTS if x['id'] == event_id), None)
    if e is None:
        raise NotFound(f'No recorded flood {event_id}')
    return e


@lru_cache(maxsize=len(EVENTS))
def _records(event_id: str):
    """(hourly weather frame in UTC, river list) of one flood."""
    import pandas as pd
    path = DATA_DIR / f"{_event(event_id)['id']}.json"
    try:
        d = json.loads(path.read_text(encoding='utf-8'))
    except OSError:
        raise Unavailable('The flood records are missing; run python -m src.backend.app.tools.fetch_floods')
    w = d['weather']
    cols = {k: np.array(v, dtype=float) for k, v in w.items() if isinstance(v, list)}
    idx = pd.date_range(w['start'], periods=len(cols['temp']), freq='h', name='time')
    df = pd.DataFrame(cols, index=idx)
    df.attrs['source'] = 'open-meteo-archive'
    return df, d['rivers']


def _hours(e: dict) -> List[datetime]:
    """Selectable hours: from midnight to midnight in India, on the records' UTC hours."""
    first = datetime.fromisoformat(e['start']).replace(tzinfo=IST) + timedelta(minutes=30)
    last = datetime.fromisoformat(e['end']).replace(tzinfo=IST) + timedelta(days=1)
    n = int((last - first).total_seconds() // 3600) + 1
    return [first.astimezone(timezone.utc) + timedelta(hours=k) for k in range(n)]


def _rivers_at(event_id: str, at: datetime) -> List[dict]:
    """Each river's last 30 days up to the day of `at`, in the shape public_data.rivers() uses."""
    day, out = at.date().isoformat(), []
    for r in _records(event_id)[1]:
        past = [{'date': d, 'discharge_m3s': q} for d, q in zip(r['date'], r['discharge_m3s']) if d <= day][-31:]
        out.append({'name': r['name'], 'history': past, 'forecast': []})
    return out


# ─── simulated callers ───────────────────────────────────────────────────────

def _observed_wetness(rain: np.ndarray, i: int) -> float:
    """routes.wetness from rain that has fallen by hour i, without any forecast: callers react to real rain."""
    from src.ml.weather.features import antecedent_precip_index
    hz = _service().hazard_cfg
    past = np.nan_to_num(rain[max(0, i - 167):i + 1])
    lim = _service().api_thresholds
    api = float(antecedent_precip_index(past, hz['api_decay_per_day'])[-1])
    return wetness_view({'api_mm': api, 'api_watch_mm': lim['watch'], 'api_warning_mm': lim['warning'],
                         'rain_24h_mm': float(past[-24:].sum()), 'hours_ahead': 0})[0]


def _service():
    svc = WEATHER._service()
    if svc is None:
        raise Unavailable('Weather model is not available', {'reason': WEATHER.error})
    return svc


def _reports(calls: List[dict]) -> tuple:
    return tuple(sorted({(round(c['lat'], 4), round(c['lng'], 4)) for c in calls
                         if c['status'] in ACTIVE and c['request'].get('emergency_type', 'flood') == 'flood'}))


def _pick_team(c: dict, load: Dict[str, int], net) -> Tuple[Optional[str], float]:
    """The live rule (dispatch.best) with the driving times of that hour: (team, minutes on the road)."""
    from src.routing.engine import NoRoute
    if all(load[t[0]] >= t[6] for t in TEAMS):
        return None, 0.0
    try:
        found = ROUTER.graph.routes_to(net, [(t[0], t[4], t[5]) for t in TEAMS], (c['lat'], c['lng']))
    except NoRoute:
        found = []
    minutes = {name: r.minutes for name, r in found}
    pick = dispatch.best([dispatch.Candidate(t[0], load[t[0]], t[6], t[7] == 'AUTO_DEPLOY', minutes.get(t[0]),
                                             ((c['lat'] - t[4]) ** 2 + (c['lng'] - t[5]) ** 2) ** 0.5) for t in TEAMS],
                         c['priority'])
    return pick.id, minutes.get(pick.id, 60.0)


def _score(c: dict, waited_h: float) -> None:
    body = {'emergency_type': 'flood', 'people_injured': 0, 'people_to_rescue': 1, **c['request']}
    w = c['wearable']
    device = None
    if w:
        s = _worn(c, int(waited_h))
        device = {'alert_level': s['alert_level'], 'ml_health_state': s['state'], 'online': True}
    c['priority'], c['score'], c['reasons'] = triage.score(body, device, waited_h * 60)


def _fingerprint(event_id: str) -> str:
    """Changes whenever the flood's records, the road map or any rule behind the scenario does."""
    df, rivers = _records(event_id)
    h = hashlib.sha256(df['rain'].to_numpy().tobytes() + json.dumps(rivers).encode())
    here, routing = Path(__file__).parent, PROJECT_ROOT / 'src' / 'routing' / 'engine.py'
    for p in (Path(__file__), here / 'dispatch.py', here / 'triage.py', here / 'routes.py', here.parent / 'seed.py', routing,
              PROJECT_ROOT / 'src' / 'ml' / 'wearable' / 'config' / 'fusion.yaml',
              PROJECT_ROOT / 'src' / 'ml' / 'wearable' / 'serving' / 'fusion.py',
              PROJECT_ROOT / 'models' / 'wearable' / 'registry.json', PROJECT_ROOT / 'models' / 'weather' / 'registry.json'):
        h.update(p.read_bytes())
    geo = PROJECT_ROOT / 'data' / 'geo'
    for p in sorted([*geo.glob('*.npz'), *geo.glob('*.json'), *recordings.RECORDINGS_DIR.glob('*.json')]):
        h.update(f'{p.name}:{p.stat().st_size}'.encode())
    return h.hexdigest()[:16]


@lru_cache(maxsize=len(EVENTS))
def _scenario(event_id: str) -> List[dict]:
    """The scenario of one flood. Working it out takes many route searches, so the result is kept on disk."""
    path = CACHE_DIR / f'{event_id}-{_fingerprint(event_id)}.json'
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        pass
    out = json.loads(json.dumps(_simulate(event_id)))
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        for old in CACHE_DIR.glob(f'{event_id}-*.json'):
            old.unlink()
        tmp = path.with_suffix('.tmp')
        tmp.write_text(json.dumps(out), encoding='utf-8')
        tmp.replace(path)
    except OSError as e:
        logger.warning('could not keep the replay scenario: %s', e)
    return out


def _simulate(event_id: str) -> List[dict]:
    """One entry per selectable hour: the recorded weather, and every simulated request with its status."""
    from src.routing.engine import Conditions
    with ROUTER.lock:
        g = ROUTER.load()
    e = _event(event_id)
    df, _ = _records(event_id)
    rain, t0 = df['rain'].to_numpy(), df.index[0]
    people = []
    for k, (trigger, request, wearable) in enumerate(CALLERS):
        area = e['areas'][k % len(e['areas'])]
        dy, dx = OFFSETS[k // len(e['areas'])]
        people.append({'trigger': trigger, 'request': request, 'wearable': wearable, 'area': area,
                       'lat': round(AREAS[area][0] + dy, 5), 'lng': round(AREAS[area][1] + dx, 5), 'armed': True, 'last': 0, 'gap': NEXT_CALL_H[0] + NEXT_CALL_H[1] * k})
    calls: List[dict] = []
    given = {p['wearable']: 0 for p in people}
    out = []
    for h, at in enumerate(_hours(e)):
        i = int((at - t0.to_pydatetime()).total_seconds() // 3600)
        wet = _observed_wetness(rain, i)
        for p in people:
            if wet < REARM_BELOW or h - p['last'] >= p['gap']:
                p['armed'] = True
            busy = any(c['person'] is p and c['status'] != 'resolved' for c in calls)
            if p['armed'] and not busy and wet >= p['trigger']:
                p['armed'], p['last'] = False, h
                which = _recording(p['wearable'], given[p['wearable']]) if p['wearable'] else -1
                given[p['wearable']] += 1                         # the next caller is another recorded person
                calls.append({**{k: p[k] for k in ('request', 'area', 'lat', 'lng')}, 'person': p,
                              'wearable': (p['wearable'], which) if which >= 0 else None,
                              'ref': f'SIM-{event_id}-{len(calls) + 1:02d}', 'created': h, 'assigned': None, 'minutes': None,
                              'team': None, 'status': 'pending'})
        for c in calls:                                          # finished work first frees the teams
            if c['assigned'] is not None and c['status'] != 'resolved':
                since = (h - c['assigned']) * 60 - GET_READY_MIN              # minutes since the team left
                c['status'] = ('resolved' if since >= c['minutes'] + AT_SCENE_H * 60 else
                               'on_scene' if since >= c['minutes'] else 'en_route' if since >= 0 else 'assigned')
        load = {t[0]: sum(c['team'] == t[0] and c['status'] in ACTIVE for c in calls) for t in TEAMS}
        waiting = [c for c in calls if c['status'] == 'pending']
        for c in waiting:
            _score(c, h - c['created'])
        net = None                                               # the roads of this hour, built when a team is needed
        for c in sorted(waiting, key=lambda c: (c['priority'], -c['score'], c['created'])):
            if c['priority'] > 2 and h - c['created'] < DISPATCHER_H:
                continue
            if net is None:
                levels = river_view({r['name']: r for r in _rivers_at(event_id, at)})[0]
                net = g.network(g.risk(Conditions(round(wet, 2), levels, _reports(calls))))
            team, minutes = _pick_team(c, load, net)
            if team:
                c['team'], c['assigned'], c['minutes'], c['status'] = team, h, minutes, 'assigned'
                load[team] += 1
        out.append({'at': _iso(at), 'rain_mm': round(float(rain[i]), 1), 'wetness': round(wet, 2),
                    'open': sum(c['status'] in ACTIVE for c in calls),
                    'waiting': sum(c['status'] == 'pending' for c in calls), 'load': load,
                    'rescued': sum(c['request']['people_to_rescue'] for c in calls if c['status'] == 'resolved'),
                    'calls': [{k: v for k, v in c.items() if k != 'person'} for c in calls]})
    return out


def _recording(kind: str, n: int) -> int:
    """Which person's recording the n-th caller with this kind of device wears; -1 if there is none."""
    recs = recordings.load().get(kind)
    return n % len(recs) if recs else -1


@lru_cache(maxsize=64)
def _track(kind: str, which: int) -> List[dict]:
    """The live health models run over one recorded person: an assessment per 1.5 s step."""
    from src.ml.wearable.open_format import FORMAT, STEP_MS, to_frames
    from src.ml.wearable.serving.open_runtime import OpenRuntime
    from src.ml.wearable.serving.runtime import DeviceRuntime
    RUNTIMES.load()
    if RUNTIMES.models is None:
        raise Unavailable('The wearable models are not available', {'reason': RUNTIMES.error})
    band = kind == 'band'
    rt = (DeviceRuntime if band else OpenRuntime)(RUNTIMES.models)
    out: List[dict] = []
    last: dict = {}
    first = 1_000_000_000
    for i, step in enumerate(recordings.load()[kind][which]['steps'][:TRACK_STEPS]):
        t = (first + i) * STEP_MS
        if band:
            values = recordings.band_values(step)
            done = [(values, rt.step(i * FRAME_PERIOD_S, values, step['rr']))]
        else:
            frames = to_frames({'format': FORMAT, 'samples': recordings.samples(step, t)}, t)[0]
            done = [(f.values, rt.step_frame(f.seq, f.values, f.rr_ms, f.meta)) for f in frames]
        for values, res in done:
            last = {'state': res['ml_health_state'], 'alert_level': res['alert_level'], 'risk': res['ml_risk_score'],
                    'evidence': res['evidence'], 'rhythm': res['rhythm'], 'notices': res['notices'],
                    'irregular_rhythm': res['heads'].get('rhythm'), **{k: round(values[c], d) if np.isfinite(values[c]) else None
                                                    for k, c, d in SHOWN}}
        out.append(last)
    return out


def _reading(kind: str, which: int, hour: int) -> int:
    """The step of the recording shown `hour` hours after the call. A recording lasts minutes and a request
    lasts hours, so each hour shows a later part. A fall recording starts half a minute after the fall."""
    fall = recordings.load()[kind][which].get('event')
    k = SERIES_STEPS + hour * HOUR_STEPS if fall is None else fall + AFTER_FALL_STEPS + hour * 5
    return min(len(_track(kind, which)) - 1, k)


def _worn(c: dict, hour: int) -> dict:
    kind, which = c['wearable']
    k, track = _reading(kind, which, hour), _track(kind, which)
    s = track[k]
    return {**s, 'alarm': s['state'] not in NOT_ALARMING, 'source': recordings.load()[kind][which]['source'],
            'series': {f: [x.get(f) for x in track[max(0, k - SERIES_STEPS):k + 1]] for f in ('bpm', 'spo2', 'acc_max_g')}}


# ─── one moment ──────────────────────────────────────────────────────────────

def _outcome(event_id: str, at: datetime, hours: int = 48) -> dict:
    """What the archive recorded over the forecast's 48 hours. Never given to the model."""
    df = _records(event_id)[0]
    nxt = df.loc[at + timedelta(hours=1):at + timedelta(hours=hours)]
    out = {key: [None if not np.isfinite(x) else round(float(x), 1) for x in nxt[col]]
           for key, col in (('temp_c', 'temp'), ('rain_mm', 'rain'), ('wind_ms', 'wind'), ('pressure_hpa', 'pres'), ('rh', 'rh'))}
    out['rain_24h_mm'] = round(float(nxt['rain'].iloc[:24].sum()), 1)
    return out


_dry = None
_normal: Dict[Tuple[float, float], object] = {}


def _routes(calls: List[dict], cond) -> Dict[str, dict]:
    """Way in, way out and the dry-day way out of every active request, on one weighted road network."""
    from src.routing.engine import AVOID, Conditions, NoRoute
    global _dry
    with ROUTER.lock:
        g = ROUTER.load()
        if _dry is None:
            _dry = g.network(g.risk(Conditions()))
    net = g.network(g.risk(cond))
    base = {t[0]: (t[4], t[5]) for t in TEAMS}
    approach: Dict[str, dict] = {}
    for team in {c['team'] for c in calls if c['status'] in ('assigned', 'en_route')}:
        ends = [(c['ref'], c['lat'], c['lng']) for c in calls if c['team'] == team and c['status'] in ('assigned', 'en_route')]
        try:
            approach.update({ref: _leg(ref, r) for ref, r in g.route(net, base[team], ends)})
        except NoRoute as e:
            logger.warning('no way in for %s: %s', team, e)
    out = {}
    for c in calls:
        here = (c['lat'], c['lng'])
        try:
            name, r = g.route(net, here, ROUTER.hospitals)[0]
            if here not in _normal:
                _normal[here] = g.route(_dry, here, ROUTER.hospitals)[0]
        except NoRoute as e:
            logger.warning('no way out for %s: %s', c['ref'], e)
            continue
        n_name, n = _normal[here]
        road = n.edges % g.m
        normal = {**_leg(n_name, n), 'flooded_m': round(float(g.length[road][net.risk[road] >= AVOID].sum()))}
        out[c['ref']] = {'approach': approach.get(c['ref']), 'exit': _leg(name, r), 'normal': normal,
                         'rerouted': name != n_name or not np.array_equal(r.edges, n.edges)}
    return out


def _build(event_id: str, k: int, at: datetime) -> dict:
    from src.routing.engine import Conditions
    e, step, svc = _event(event_id), _scenario(event_id)[k], _service()
    obs = _records(event_id)[0].loc[:at].iloc[-HISTORY_H:]        # nothing after `at` reaches the model
    fc = svc.forecast(obs, hours=48)
    wet, why = wetness_view(fc['wetness'])
    history = _rivers_at(event_id, at)
    levels, why_r = river_view({r['name']: r for r in history})
    active = [c for c in step['calls'] if c['status'] in ACTIVE]
    reports = _reports(active)
    if reports:
        why_r.append(f"{len(reports)} simulated flood report{'s' if len(reports) > 1 else ''} on the map")
    routes = _routes(active, Conditions(round(wet, 2), levels, reports))
    wearers, requests = [], []
    for c in active:
        if c['wearable']:
            wearers.append({'reference_id': c['ref'], 'kind': c['wearable'][0], 'area': c['area'], 'lat': c['lat'],
                            'lng': c['lng'], **_worn(c, k - c['created'])})
        requests.append({'reference_id': c['ref'], 'area': c['area'], 'lat': c['lat'], 'lng': c['lng'], 'status': c['status'],
                         'priority': c['priority'], 'priority_score': c['score'], 'priority_reasons': c['reasons'],
                         'people_to_rescue': c['request']['people_to_rescue'], 'team': c['team'],
                         'created_at': _iso(at - timedelta(hours=k - c['created'])),
                         'arrives_at': None if c['assigned'] is None or c['status'] == 'on_scene' else
                         _iso(at + timedelta(minutes=(c['assigned'] - k) * 60 + GET_READY_MIN + c['minutes'])),
                         'wearable': c['wearable'] and c['wearable'][0], 'route': routes.get(c['ref'])})
    requests.sort(key=lambda r: (r['priority'], -r['priority_score'], r['created_at']))
    return {'event': event_id, 'at': _iso(at), 'current': svc.current(obs), 'forecast': fc, 'outcome': _outcome(event_id, at),
            'wetness': round(wet, 2), 'conditions': why + why_r,
            'rivers': [{'name': r['name'], 'lat': lat, 'lng': lng, 'discharge_m3s': r['history'][-1]['discharge_m3s'],
                        'level': lv} for r, lv, (_, lat, lng) in zip(history, levels, RIVERS)],
            'requests': requests, 'wearables': wearers, 'rescued': step['rescued'],
            'teams': [{'name': t[0], 'lat': t[4], 'lng': t[5], 'load': step['load'][t[0]], 'capacity': t[6]} for t in TEAMS],
            'note': e['note'],
            'attribution': '© OpenStreetMap contributors, Overture Maps; terrain Copernicus DEM; weather and river '
                           'data Open-Meteo.com (CC BY 4.0), ERA5, ECMWF and GloFAS'}


_frames: 'OrderedDict[Tuple[str, int], dict]' = OrderedDict()
_lock = threading.Lock()                       # one computation at a time: the live service comes first


def events() -> List[dict]:
    out = []
    for e in EVENTS:
        steps = _scenario(e['id'])
        first = next((i for i, s in enumerate(steps) if s['at'] >= e.get('focus', '')), 0)
        peak = max(range(first, len(steps)), key=lambda i: (steps[i]['open'], steps[i]['wetness']))
        out.append({**{k: e[k] for k in ('id', 'title', 'start', 'end', 'note', 'sources')}, 'peak_at': steps[peak]['at'],
                    'steps': [{k: s[k] for k in ('at', 'rain_mm', 'wetness', 'open', 'waiting')} for s in steps]})
    return out


def frame(event_id: str, at: str) -> dict:
    e = _event(event_id)
    try:
        t = datetime.fromisoformat(at.replace('Z', '+00:00'))
    except ValueError:
        raise AppError('`at` must be an ISO-8601 timestamp', status=422, code='validation_error')
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    hours = _hours(e)
    k = int((t - hours[0]).total_seconds() // 3600)
    if not 0 <= k < len(hours):
        raise AppError(f"Choose a time from {e['start']} to {e['end']}", status=422, code='out_of_range')
    key = (event_id, k)
    with _lock:
        if key not in _frames:
            _frames[key] = _build(event_id, k, hours[k])
            while len(_frames) > FRAME_CACHE:
                _frames.popitem(last=False)
        _frames.move_to_end(key)
        return _frames[key]
