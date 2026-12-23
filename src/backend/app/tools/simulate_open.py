"""Simulated wearables of other makes, sending the open format (docs/ANY_WEARABLE.md).

The readings are RECORDINGS of real people from public datasets that no served model was trained on
(recordings.py): hospital patients and study volunteers, re-timed to now, one person after another. They were
not made with these products, and the falls are acted. `simulate.py` does the same through the band path.

A device whose recordings are missing sends invented numbers instead and its label says so; `--invented` does
that for all of them.

    python -m src.backend.app.tools.simulate_open --api http://localhost:8000
"""

from __future__ import annotations

import argparse
import math
import random
import time
from dataclasses import dataclass
from typing import Callable, List, Optional

import httpx

from src.ml.wearable.open_format import FORMAT, STEP_MS

from . import recordings
from .simulate import _admin_token, ensure_devices

BACKLOG_STEPS = 200            # 5 min of history first, so the checks have their windows at once
BATCH_STEPS = 100
EVENT_STEP = 240               # the oxygen drop and the fall happen one minute after the start


def _hr(t: int, i: int, base: float, **extra) -> dict:
    return {'type': 'heart_rate', 't': t, 'value': round(base + 6 * math.sin(i / 25) + random.uniform(-1.5, 1.5)), **extra}


def _beats(t: int, bpm: float) -> dict:
    return {'type': 'rr_interval', 't': t, 'values': [round(60_000 / bpm + random.uniform(-25, 25)) for _ in range(2)]}


def _wrist(t: int, i: int) -> dict:
    """1.5 s at 50 Hz: ordinary movement, then one hard impact, then a still arm."""
    if i < EVENT_STEP:
        rows = [[0.15 * math.sin((i * 75 + k) / 9) + random.gauss(0, 0.12), random.gauss(0, 0.15),
                 1 + 0.2 * math.sin((i * 75 + k) / 13) + random.gauss(0, 0.1)] for k in range(75)]
    else:
        rows = [[random.gauss(0.98, 0.004), random.gauss(0, 0.004), random.gauss(0.1, 0.004)] for _ in range(75)]
        if i == EVENT_STEP:
            for k in range(20, 32):
                rows[k] = [0.05, 0.05, 0.1]                                     # free fall
            for k, g in enumerate((3.5, 7.0, 5.2, 2.4)):
                rows[32 + k] = [g, 0.6 * g, 0.4 * g]
    return {'type': 'acceleration', 't': t, 'hz': 50, 'placement': 'wrist', 'values': rows}


def whoop(i: int, t: int) -> List[dict]:
    return [_hr(t, i, 68)]


def strap(i: int, t: int) -> List[dict]:
    s = _hr(t, i, 92, contact=True)
    return [s, _beats(t, s['value'])]


def oximeter(i: int, t: int) -> List[dict]:
    spo2 = 97 if i < EVENT_STEP else max(82, 97 - (i - EVENT_STEP) * 0.5)
    return [_hr(t, i, 84), {'type': 'spo2', 't': t, 'value': round(spo2)}]


def watch(i: int, t: int) -> List[dict]:
    s = _hr(t, i, 78, contact=True)
    return [s, _beats(t, s['value']), _wrist(t, i)]


def fitbit(i: int, t: int) -> List[dict]:
    return [_hr(t, i, 71)] if i % 4 == 0 else []


@dataclass
class Persona:
    device_id: str
    label: str
    make: dict
    samples: Callable[[int, int], List[dict]]
    place: Optional[tuple] = None
    delay_s: int = 0
    recorded: str = ''             # kind of recording that stands in for this device


def playlist(kind: str) -> List[dict]:
    """Steps of the recorded people one after another, repeated by the caller. An uneventful one comes first, so
    that an emergency happens a few minutes after the start and not in the past."""
    recs = recordings.load().get(kind, [])
    if kind == 'oximeter':
        recs = recs[1:] + recs[:1]
    out = []
    for i, r in enumerate(recs):
        if i == 0 and 'event' in r:                 # daily activities of others before the first fall
            for other in recs[1:5]:
                out += other['steps'][:other['event'] - 12]
        out += r['steps']
    return out


PERSONAS = [
    Persona('SIM-WHOOP', 'Simulated: WHOOP, heart rate only', {'vendor': 'WHOOP', 'interval_s': 1}, whoop, (13.0418, 80.2341), recorded='heart_rate'),
    Persona('SIM-STRAP', 'Simulated: chest strap with beats', {'vendor': 'Chest strap', 'interval_s': 1}, strap, (12.9791, 80.2210), recorded='strap'),
    Persona('SIM-OXI', 'Simulated: finger oximeter', {'vendor': 'Oximeter', 'interval_s': 1}, oximeter, (13.0120, 80.2410), recorded='oximeter'),
    Persona('SIM-WATCH', 'Simulated: watch app', {'vendor': 'Galaxy Watch', 'os': 'Wear OS', 'interval_s': 1.5}, watch, (13.0827, 80.2707), recorded='watch'),
    Persona('SIM-FITBIT', 'Simulated: Fitbit, 10 min late', {'vendor': 'Google Health', 'interval_s': 900}, fitbit, None, 600, recorded='heart_rate'),
]


def main(argv: Optional[List[str]] = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--api', default='http://localhost:8000')
    ap.add_argument('--user', default='admin')
    ap.add_argument('--password', default='trident-demo-2026')
    ap.add_argument('--steps', type=int, default=0, help='stop after this many 1.5 s steps (0 = until Ctrl+C)')
    ap.add_argument('--fast', action='store_true', help='do not wait between steps: pretend they were in the past')
    ap.add_argument('--invented', action='store_true', help='send invented readings, not recordings')
    args = ap.parse_args(argv)
    if args.fast and not args.steps:
        ap.error('--fast needs --steps')
    tracks = {p.device_id: [] if args.invented else playlist(p.recorded) for p in PERSONAS}
    for p in PERSONAS:
        p.label += '' if tracks[p.device_id] else ' (invented readings)'
    with httpx.Client(base_url=args.api, timeout=30) as c:
        keys = ensure_devices(c, _admin_token(c, args.user, args.password), PERSONAS, kind='open')
        session = f'sim-{int(time.time())}'
        ahead = args.steps if args.fast else BACKLOG_STEPS
        first = int(time.time() * 1000) // STEP_MS - ahead
        last_state, i = {}, 0
        while not args.steps or i < args.steps:
            n = min(BATCH_STEPS, int(time.time() * 1000) // STEP_MS - first - i, (args.steps or i + BATCH_STEPS) - i)
            if n <= 0:
                time.sleep(0.5)
                continue
            for p in PERSONAS:
                samples = []
                for k in range(i, i + n):
                    t = (first + k) * STEP_MS - p.delay_s * 1000
                    track = tracks[p.device_id]
                    if not track:
                        samples += p.samples(k, t)
                    elif p.delay_s:                                             # synced heart rate: every 6 s
                        samples += recordings.samples(track[(k + len(track) // 2) % len(track)], t, False) if k % 4 == 0 else []
                    else:
                        samples += recordings.samples(track[k % len(track)], t, p.recorded != 'heart_rate')
                    if p.place and k % 10 == 0:
                        samples.append({'type': 'location', 't': t, 'lat': p.place[0], 'lng': p.place[1], 'accuracy_m': 12})
                r = c.post('/api/v1/telemetry/open', headers={'X-Device-Key': keys[p.device_id]},
                           json={'format': FORMAT, 'session_id': session, 'device': p.make, 'samples': samples})
                r.raise_for_status()
                state = r.json()['state']['ml_health_state']
                if state != last_state.get(p.device_id):
                    print(f"[{p.device_id}] {state}; checks: {', '.join(r.json()['checks']) or 'none'}")
                    last_state[p.device_id] = state
            i += n


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        pass
