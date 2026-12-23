"""The wearer and caller side of a demo: an HTTP client that behaves like bands, watches and phones.

Every reading goes to /telemetry or /telemetry/open with a device key and every request to the public form or the SMS
intake, so the platform cannot tell a demo wearer from a real one. The lab only knows what the platform answers.

A band keeps its last 320 frames (8 min) while it has no link and sends them in order afterwards, like the firmware.
`speed` makes a band's own clock run faster: the rules use that clock, so five minutes of lying still pass in 30 s
at 10x. Watches and oximeters stamp readings with the real time and always run at 1x.
"""

from __future__ import annotations

import math
import random
import threading
import time
from collections import deque
from typing import Callable, Dict, List, Optional

import httpx

from src.ml.wearable.open_format import FORMAT, STEP_MS
from src.ml.wearable.schema import FRAME_PERIOD_S

from ..tools import recordings
from ..tools.simulate import _payload
from .inject import Injector

PREFIX = 'DEMO-'                        # device ids
KEY = 'trident-demo-lab-'               # idempotency keys and SMS message ids: how clean-up finds demo requests
NOTE = 'Demo request, not a real person'
BUFFER_FRAMES = 320
HISTORY_STEPS = 200                     # open devices: 5 min of readings first, so the checks have their windows
SPEEDS = (1, 4, 10)
BOX = (13.000, 13.100, 80.185, 80.245)  # land in Chennai between the team bases
KINDS = {                               # recording kind: (label, device kind, make)
    'band': ('Trident band, stress study volunteer', 'band', None),
    'band_fall': ('Trident band, acted fall, then lying still', 'band', None),
    'oximeter': ('Finger oximeter, hospital patient', 'open', {'vendor': 'Oximeter', 'interval_s': 1}),
    'strap': ('Chest strap, hospital patient', 'open', {'vendor': 'Chest strap', 'interval_s': 1}),
    'watch': ('Watch, daily activities, then an acted fall', 'open', {'vendor': 'Watch', 'interval_s': 1.5}),
    'heart_rate': ('Heart rate only, stress study volunteer', 'open', {'vendor': 'WHOOP', 'interval_s': 1}),
}


def catalogue() -> List[dict]:
    """The recordings a demo wearer can play. The id is stable: kind and position in the file."""
    out = []
    for kind, (label, device, _) in KINDS.items():
        for i, r in enumerate(recordings.load().get(kind, [])):
            s = r['source']
            out.append({'id': f'{kind}:{i}', 'kind': kind, 'device': device, 'minutes': round(len(r['steps']) * 1.5 / 60),
                        'label': f"{label} {s['subject']}" + (f" ({s['note']})" if s.get('note') else ''),
                        'dataset': s['title'], 'url': s['url']})
    return out


class ApiFailure(RuntimeError):
    def __init__(self, r: httpx.Response):
        try:
            self.message = r.json()['error']['message']
        except Exception:
            self.message = r.text[:200]
        self.status = r.status_code
        super().__init__(f'HTTP {r.status_code}: {self.message}')


class Wearer(threading.Thread):
    """One demo wearer: plays a recording into the platform until stopped."""

    def __init__(self, lab: 'Lab', device_id: str, recording: str, speed: int, place: tuple):
        super().__init__(daemon=True, name=device_id)
        kind, i = recording.split(':')
        self.rec = recordings.load()[kind][int(i)]
        self.kind, (self.label, self.device, self.make) = kind, KINDS[kind]
        self.recording, self.lab, self.device_id, self.place = recording, lab, device_id, place
        self.speed = speed if self.device == 'band' else 1
        self.injector = Injector(seed=sum(map(ord, device_id)))
        self.boot = int(time.time() * 1000) % 100_000_000
        self.stopped = threading.Event()
        self.link = True
        self.key = ''
        self.lock = threading.Lock()
        self.buffer: deque = deque()
        self.dropped = self.sent = self.duplicates = 0
        self.press: Optional[int] = None                  # SOS button: repeated until the platform confirms
        self.presses = 0
        self.sos_ref: Optional[str] = None
        self.acks: List[int] = []
        self.commands: List[str] = []
        self.state: dict = {'ml_health_state': None, 'ml_risk_score': None, 'alert_level': 'none'}
        self.error: Optional[str] = None
        self.last_values: dict = {}

    # ─── readings ───────────────────────────────────────────────────────────

    def _step(self, i: int) -> dict:
        return self.rec['steps'][i % len(self.rec['steps'])]

    def _band_frame(self, seq: int) -> dict:
        s = self._step(seq)
        with self.lock:
            v, rr = self.injector.apply(seq * FRAME_PERIOD_S, recordings.band_values(s), list(s['rr']))
        f = _payload({**v, 'rr_ms': rr}, self.device_id, seq + 1, self.boot)
        f['fw'] = 'demo'
        f['gps'].update(lat=self.place[0] + random.uniform(-2e-5, 2e-5), lng=self.place[1] + random.uniform(-2e-5, 2e-5))
        if math.isfinite(v['power_batt_v']):
            f['power']['batt_v'] = round(v['power_batt_v'], 2)
        self.last_values = {'bpm': v['ppg_bpm'], 'spo2': v['ppg_spo2'], 'skin_c': v['temp_skin_c'], 'eda_us': v['eda_us'],
                            'acc_std_g': v['imu_acc_std_g']}
        return f

    def _open_step(self, i: int, t: int) -> List[dict]:
        s = self._step(i)
        out = recordings.samples(s, t, self.kind != 'heart_rate')
        if i % 10 == 0:
            out.append({'type': 'location', 't': t, 'lat': self.place[0], 'lng': self.place[1], 'accuracy_m': 12})
        self.last_values = {'bpm': s.get('hr', math.nan), 'spo2': s.get('spo2', math.nan)}
        return out

    # ─── sending ────────────────────────────────────────────────────────────

    def _post(self, c: httpx.Client, path: str, body: dict) -> Optional[dict]:
        try:
            r = c.post(path, json=body)
        except httpx.HTTPError as e:
            self.error = f'cannot reach the platform ({type(e).__name__}), keeping the readings'
            return None
        if r.status_code != 200:
            self.error = str(ApiFailure(r))
            return None
        self.error = None
        out = r.json()
        self.sent += out['accepted']
        self.duplicates += out['duplicates']
        if out['state'] != self.state:
            old, self.state = self.state, out['state']
            if old['ml_health_state'] != self.state['ml_health_state']:
                self.lab.log('platform', self.device_id, f"health state: {self.state['ml_health_state']}",
                             self.state['alert_level'])
        if out.get('sos'):
            if out['sos']['reference_id'] != self.sos_ref:
                self.sos_ref = out['sos']['reference_id']
                self.lab.refs.append(self.sos_ref)
                self.lab.log('platform', self.device_id, f'SOS button confirmed as request {self.sos_ref}')
            self.press = None
        for cmd in out.get('commands', []):
            self.acks.append(cmd['id'])
            self.commands.append(cmd['action'])
            self.lab.log('platform', self.device_id, f"command to the band: {cmd['action']}")
        return out

    def _run_band(self, c: httpx.Client) -> None:
        seq, start = 0, time.monotonic()
        while not self.stopped.is_set():
            due = int((time.monotonic() - start) / FRAME_PERIOD_S * self.speed) + 1
            while seq < due:
                self.buffer.append(self._band_frame(seq))
                if len(self.buffer) > BUFFER_FRAMES:
                    self.buffer.popleft()
                    self.dropped += 1
                seq += 1
            while self.link and self.buffer and not self.stopped.is_set():
                batch = [dict(f) for f in list(self.buffer)[:100]]
                if self.press is not None:
                    batch[-1]['sos'] = {'press_id': self.press, 'active': True}
                acks, self.acks = self.acks, []
                if self._post(c, '/api/v1/telemetry', {'frames': batch, 'acks': acks}) is None:
                    self.acks = acks + self.acks
                    self.stopped.wait(1.5)
                    break
                for _ in batch:
                    self.buffer.popleft()
            self.stopped.wait(max(0.05, FRAME_PERIOD_S / min(self.speed, 2)))

    def _run_open(self, c: httpx.Client) -> None:
        # the first readings are a few minutes old; an event in the recording then happens soon after the start
        history = HISTORY_STEPS if 'event' not in self.rec else min(HISTORY_STEPS, max(0, self.rec['event'] - 8))
        offset = max(0, self.rec['event'] - 8 - history) if 'event' in self.rec else 0
        first = int(time.time() * 1000) // STEP_MS - history
        i = 0
        while not self.stopped.is_set():
            due = int(time.time() * 1000) // STEP_MS - first
            while i < due:
                self.buffer.append(self._open_step(i + offset, (first + i) * STEP_MS))
                i += 1
                while len(self.buffer) > BUFFER_FRAMES:
                    self.buffer.popleft()
                    self.dropped += 1
            while self.link and self.buffer and not self.stopped.is_set():
                batch = list(self.buffer)[:100]
                body = {'format': FORMAT, 'session_id': f'demo-{self.boot}', 'device': self.make,
                        'samples': [x for step in batch for x in step]}
                if self.press is not None:
                    body['sos'] = {'press_id': self.press, 'active': True}
                if self._post(c, '/api/v1/telemetry/open', body) is None:
                    self.stopped.wait(1.5)
                    break
                for _ in batch:
                    self.buffer.popleft()
            self.stopped.wait(0.75)

    def run(self) -> None:
        with self.lab.client(headers={'X-Device-Key': self.key}) as c:
            (self._run_band if self.device == 'band' else self._run_open)(c)

    # ─── what the operator does ─────────────────────────────────────────────

    def inject(self, signals: dict, ramp_s: float = 60.0) -> None:
        if signals and self.device != 'band':
            raise ValueError('Signals can only be injected into a Trident band')
        with self.lock:
            self.injector.set(signals, ramp_s)
        what = ', '.join(f'{k} {v:g}' if isinstance(v, float) else k for k, v in self.injector.signals.items())
        self.lab.log('input', self.device_id, f'injected signal: {what}, over {ramp_s:g} s' if what else 'recording as it is')

    def set_link(self, on: bool) -> None:
        self.link = on
        self.lab.log('input', self.device_id, 'connection restored' if on else 'connection cut')

    def press_sos(self) -> None:
        self.presses += 1
        self.press = self.boot % 1_000_000 * 100 + self.presses
        self.lab.log('input', self.device_id, 'SOS button pressed')

    def view(self) -> dict:
        return {'device_id': self.device_id, 'recording': self.recording, 'label': f"{self.label} {self.rec['subject']}",
                'device': self.device, 'dataset': self.rec['source']['title'], 'speed': self.speed, 'link': self.link,
                'signals': self.injector.signals, 'ramp_s': self.injector.ramp_s, 'state': self.state,
                'values': {k: round(v, 2) if v is not None and math.isfinite(v) else None for k, v in self.last_values.items()},
                'buffered': len(self.buffer), 'dropped': self.dropped, 'sent': self.sent, 'duplicates': self.duplicates, 'sos_ref': self.sos_ref,
                'sos_waiting': self.press is not None, 'error': self.error}


class Lab:
    """Demo wearers and callers of one platform. `token` is a staff token for the steps a dispatcher would do."""

    def __init__(self, api: str, token: str = '', relogin: Optional[Callable[[], str]] = None, transport=None):
        self.api, self.token, self.relogin, self.transport = api, token, relogin, transport
        self.wearers: Dict[str, Wearer] = {}
        self.refs: List[str] = []
        self.entries: deque = deque(maxlen=400)
        self.n = 0
        self.guard = threading.Lock()
        self.used: List[tuple] = []
        self.teams_off: List[int] = []
        self.seen: dict = {}
        self.http = self.client()

    def client(self, **kw) -> httpx.Client:
        return httpx.Client(base_url=self.api, timeout=60, transport=self.transport, trust_env=False, **kw)

    def log(self, side: str, who: str, text: str, level: str = 'none') -> None:
        """`input`: what the demo did. `platform`: what came back."""
        with self.guard:
            self.n += 1
            self.entries.append({'n': self.n, 'at': time.time(), 'side': side, 'who': who, 'text': text, 'level': level})

    def raw(self, method: str, path: str, **kw) -> httpx.Response:
        r = self.http.request(method, f'/api/v1{path}', headers={'Authorization': f'Bearer {self.token}', **kw.pop('headers', {})}, **kw)
        if r.status_code == 401 and self.relogin:
            self.token = self.relogin()
            r = self.http.request(method, f'/api/v1{path}', headers={'Authorization': f'Bearer {self.token}'}, **kw)
        return r

    def call(self, method: str, path: str, **kw):
        r = self.raw(method, path, **kw)
        if r.status_code >= 400:
            raise ApiFailure(r)
        return r.json() if r.content else None

    # ─── wearers ────────────────────────────────────────────────────────────

    def place(self) -> tuple:
        """A spot in Chennai at least 300 m from the demo's other spots, so requests are not taken for duplicates."""
        with self.guard:
            for _ in range(200):
                p = (random.uniform(BOX[0], BOX[1]), random.uniform(BOX[2], BOX[3]))
                if all(math.hypot(p[0] - q[0], p[1] - q[1]) > 0.0028 for q in self.used):
                    break
            self.used.append(p)
            return p

    def add(self, name: str, recording: str, speed: int = 1, place: Optional[tuple] = None,
            signals: Optional[dict] = None, ramp_s: float = 60.0) -> Wearer:
        device_id = PREFIX + name
        self.remove(device_id)
        w = Wearer(self, device_id, recording, speed, place or self.place())
        reg = self.raw('POST', '/devices', json={'device_id': device_id, 'label': f'Demo: {w.label}'[:128], 'kind': w.device})
        if reg.status_code == 409:
            kind = next(d['kind'] for d in self.call('GET', '/devices') if d['device_id'] == device_id)
            if kind != w.device:
                raise ValueError(f'{device_id} already exists as another kind of device; end the demo first')
            reg = self.raw('POST', f'/devices/{device_id}/rotate-key')
            for a in self.alerts(device_id):              # an old open alert would hide the new one
                self.raw('POST', f"/alerts/{a['id']}/resolve", json={'note': 'demo restarted'})
        if reg.status_code >= 400:
            raise ApiFailure(reg)
        w.key = reg.json()['api_key']
        if signals:
            w.inject(signals, ramp_s)
        self.wearers[device_id] = w
        self.log('input', device_id, f"wearer started: {w.label} {w.rec['subject']}, {w.speed}x")
        w.start()
        return w

    def remove(self, device_id: str) -> None:
        w = self.wearers.pop(device_id, None)
        if w is not None:
            w.stopped.set()
            if w.is_alive():
                w.join(timeout=10)

    def alerts(self, device_id: str, state: Optional[str] = None) -> List[dict]:
        return [a for a in self.call('GET', '/alerts') if a['device_id'] == device_id and a['status'] != 'resolved'
                and (state is None or a['state'] == state)]

    def device(self, device_id: str) -> dict:
        return next(d for d in self.call('GET', '/devices') if d['device_id'] == device_id)

    # ─── callers ────────────────────────────────────────────────────────────

    def web_request(self, key: Optional[str] = None, **fields) -> dict:
        """The public form, with the same call the form makes. `key` repeats an earlier submission."""
        lat, lng = fields.pop('place', None) or self.place()
        body = {'name': 'Demo caller', 'age': None, 'phone': f'90000{random.randint(10000, 99999)}', 'address': 'Demo address',
                'city': 'Chennai', 'people_to_rescue': 1, 'people_injured': 0, 'food_availability': 'adequate',
                'water_availability': 'adequate', 'emergency_type': 'flood', 'latitude': round(lat, 5),
                'longitude': round(lng, 5), 'additional_info': NOTE, **fields}
        self.log('input', 'caller', f"form sent: {body['emergency_type']}, {body['people_to_rescue']} people, {body['people_injured']} injured")
        r = self.http.post('/api/v1/sos', json=body, headers={'Idempotency-Key': key or f'{KEY}{random.getrandbits(64):x}'})
        if r.status_code >= 400:
            raise ApiFailure(r)
        return self._accepted(r.json())

    def sms(self, text: str, sender: Optional[str] = None, message_id: Optional[str] = None) -> dict:
        self.log('input', 'caller', f'SMS sent: {text}')
        return self._accepted(self.call('POST', '/sms/test', json={
            'from': sender or f'+9190000{random.randint(10000, 99999)}', 'text': text, 'id': message_id or f'{KEY}{random.getrandbits(64):x}'}))

    def _accepted(self, out: dict) -> dict:
        ref = out['reference_id']
        if ref not in self.refs:
            self.refs.append(ref)
            self.log('platform', ref, f"request received, priority P{out['priority']}")
        return out

    def sos(self, ref: str) -> dict:
        return self.call('GET', f'/sos/{ref}')

    def close(self, ref: str) -> None:
        for _ in range(3):                                # a background job may change it in between
            r = self.sos(ref)
            if r['status'] in ('resolved', 'cancelled'):
                return
            if self.raw('PATCH', f'/sos/{ref}/status', json={'status': 'cancelled', 'version': r['version'],
                                                            'note': 'demo ended'}).status_code < 400:
                return

    def teams_out(self) -> int:
        """Take every team off duty, as the Teams panel does. Returns how many."""
        n = 0
        for t in self.call('GET', '/teams'):
            if t['is_available']:
                self.call('PATCH', f"/teams/{t['id']}", json={'is_available': False})
                self.teams_off.append(t['id'])
                n += 1
        self.log('input', 'teams', f'{n} teams taken off duty')
        return n

    def teams_back(self) -> None:
        off, self.teams_off = self.teams_off, []
        for i in off:
            self.call('PATCH', f'/teams/{i}', json={'is_available': True})
        if off:
            self.log('input', 'teams', f'{len(off)} teams back on duty')

    # ─── what the platform decided ──────────────────────────────────────────

    def watch(self) -> None:
        """Log new alerts and new timeline entries of the demo's requests."""
        for a in reversed(self.call('GET', '/alerts')):
            if a['device_id'].startswith(PREFIX) and a['device_id'] in self.wearers and a['status'] == 'open' and ('a', a['id']) not in self.seen:
                self.seen['a', a['id']] = True
                self.log('platform', a['device_id'], f"alert {a['state']}: {'; '.join(a['evidence'][:3])}", 'critical')
        known = set(self.refs)
        for r in self.call('GET', '/sos', params={'sort': 'recent', 'limit': 100})['items']:
            ref = r['reference_id']
            if ref not in known or self.seen.get(ref, (0, 0))[0] == r['version']:
                continue
            history = self.sos(ref)['history']
            for e in history[self.seen.get(ref, (0, 0))[1]:]:
                if e.get('text') or e.get('status') not in (None, 'pending'):
                    self.log('platform', ref, e.get('text') or f"status: {e['status']}")
            self.seen[ref] = (r['version'], len(history))

    def stop(self) -> None:
        """Stop the wearers and undo what the demo changed; the records stay."""
        for w in self.wearers.values():
            w.stopped.set()
        for d in list(self.wearers):
            self.remove(d)
        self.teams_back()
        for ref in self.refs:
            self.close(ref)
        self.refs, self.used, self.seen = [], [], {}
