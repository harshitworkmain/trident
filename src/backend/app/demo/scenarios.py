"""The situations of a demo, each with what the platform must do.

A scenario only acts as wearers, callers and a dispatcher (lab.py) and then reads the platform's answer. A failed
expectation is reported as failed; nothing is retried or adjusted to make it pass.

`source` says where the body signals come from: `recorded` (a real person's readings), `injected` (a recording with
signals replaced: proves the rule, not its accuracy) or `none`. `lane`: `health` scenarios are independent and may run
side by side, `desk` scenarios share the teams and run one at a time, `server` scenarios need a throwaway server they
can break (tools/demo.py).
"""

from __future__ import annotations

import random
import time
import traceback
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

from ..tools import recordings
from .inject import PRESETS
from .lab import KEY, PREFIX, ApiFailure, Lab

GROUPS = {'recorded': 'Health states, real recordings', 'injected': 'Health states, injected signals',
          'quiet': 'Must not raise a false alarm', 'request': 'Requests for help', 'dispatch': 'Teams and routes',
          'fault': 'Faults and fallbacks', 'world': 'Weather and past floods'}
# enough points for P2, which is dispatched without a dispatcher
URGENT = {'people_to_rescue': 5, 'people_injured': 3, 'water_availability': 'none', 'food_availability': 'none'}
LEARN_S = 150                      # the band learns the wearer's own normal first (2 min)


class Failed(AssertionError):
    pass


class Skipped(Exception):
    pass


@dataclass
class Scenario:
    id: str
    title: str
    group: str
    expected: str
    run: Callable
    source: str = 'none'
    lane: str = 'health'
    seconds: int = 30


SCENARIOS: Dict[str, Scenario] = {}


def scenario(id: str, title: str, group: str, expected: str, **kw):
    def add(fn):
        SCENARIOS[id] = Scenario(id, title, group, expected, fn, **kw)
        return fn
    return add


@dataclass
class Run:
    """One execution: the steps taken and the checks made, in order."""
    scenario: Scenario
    lab: Lab
    speed: int = 10
    server: object = None                 # tools/demo.py: start, kill
    status: str = 'running'
    lines: List[dict] = field(default_factory=list)
    started: float = field(default_factory=time.time)
    ended: Optional[float] = None
    cancelled: bool = False

    def say(self, text: str, ok: Optional[bool] = None) -> None:
        self.lines.append({'text': text, 'ok': ok, 't': round(time.time() - self.started, 1)})

    def check(self, text: str, ok, got: str = '') -> None:
        self.say(text + (f' ({got})' if got else ''), bool(ok))
        if not ok:
            raise Failed(text)

    def wait(self, text: str, fn: Callable, timeout: float, got: Optional[Callable] = None):
        """Poll until `fn` returns something true; the value is returned."""
        end = time.time() + timeout
        while True:
            v = fn()
            if v:
                self.say(text + (f' ({got(v)})' if got else ''), True)
                return v
            if self.cancelled:
                raise Failed('stopped by the operator')
            if time.time() > end:
                self.say(f'{text}: not seen within {timeout:.0f} s', False)
                raise Failed(text)
            time.sleep(0.5)

    # ─── common steps ───────────────────────────────────────────────────────

    @property
    def name(self) -> str:
        return self.scenario.id.upper().replace('_', '-')[:40]

    def wearer(self, recording: str, tag: str = '', **kw):
        kind, i = recording.split(':')
        if len(recordings.load().get(kind, [])) <= int(i):
            raise Skipped('this recording is not on this computer (data/recordings/hifd.json)')
        w = self.lab.add(self.name + tag, recording, kw.pop('speed', self.speed), **kw)
        self.say(f"{w.device_id}: {w.label} {w.rec['subject']}" + (f' at {w.speed}x' if w.speed > 1 else ''))
        return w

    def settle(self, w, seconds: float = LEARN_S) -> None:
        """Let the band learn this person's normal values."""
        self.wait(f'{seconds:.0f} s of ordinary readings accepted', lambda: w.sent * 1.5 >= seconds, 30 + seconds / w.speed)

    def preset(self, w, name: str) -> None:
        label, signals, ramp = PRESETS[name]
        w.inject(signals, ramp)
        self.say(f'Injected: {label}')

    def alarm(self, w, state: str, body_s: float) -> dict:
        """The alert for `state`; `body_s` is how much of the wearer's time it may take."""
        a = self.wait(f'Alert {state}', lambda: self.lab.alerts(w.device_id, state), 25 + body_s / w.speed,
                      lambda v: '; '.join(v[0]['evidence'][:3]))[0]
        return a

    def quiet(self, w, body_s: float) -> None:
        """No alert while `body_s` of the wearer's time passes."""
        start = w.sent
        self.wait(f'{body_s:.0f} s of readings assessed', lambda: (w.sent - start) * 1.5 >= body_s, 30 + body_s / w.speed)
        a = self.lab.alerts(w.device_id)
        self.check('No alert was raised', not a, ', '.join(x['state'] for x in a))


def execute(s: Scenario, lab: Lab, speed: int = 10, server=None, run: Optional[Run] = None) -> Run:
    r = run or Run(s, lab, speed, server)
    try:
        s.run(r)
        r.status = 'passed'
    except Skipped as e:
        r.status = 'skipped'
        r.say(str(e))
    except Failed:
        r.status = 'failed'
    except ApiFailure as e:
        r.status = 'failed'
        r.say(f'The platform refused a step: {e}', False)
    except Exception as e:
        r.status = 'failed'
        r.say(f'{type(e).__name__}: {e} ({traceback.extract_tb(e.__traceback__)[-1].name})', False)
    finally:
        try:
            for d in [d for d in lab.wearers if d.startswith(PREFIX + r.name)]:
                lab.remove(d)
            if s.lane != 'health':
                lab.teams_back()
        except Exception as e:
            r.say(f'Clean-up problem: {e}')
        r.ended = time.time()
    return r


# ─── health states: real recordings ──────────────────────────────────────────

@scenario('fall_still', 'Fall, then lying still', 'recorded', 'Concussive stasis alert once the wearer has been still for 30 s',
          source='recorded', seconds=30)
def _(r: Run):
    r.alarm(r.wearer('band_fall:0'), 'CONCUSSIVE_STASIS', 200)


@scenario('watch_fall', 'Fall seen by an ordinary watch', 'recorded', 'The same alert from another make of device, in real time',
          source='recorded', seconds=60)
def _(r: Run):
    r.alarm(r.wearer('watch:0'), 'CONCUSSIVE_STASIS', 90)


@scenario('low_oxygen', 'Low blood oxygen in a hospital patient', 'recorded', 'Aspiration / hypoxia alert', source='recorded', seconds=10)
def _(r: Run):
    r.alarm(r.wearer('oximeter:0'), 'ASPIRATION_HYPOXIA', 60)


@scenario('irregular_heart', 'Patient with atrial fibrillation', 'recorded', 'A notice for staff, and no emergency alarm', source='recorded')
def _(r: Run):
    w = r.wearer('strap:0')
    r.wait('Notice "irregular heartbeat"', lambda: any(n['code'] == 'IRREGULAR_RHYTHM' for n in r.lab.device(w.device_id)['notices']), 60)
    r.quiet(w, 15)


@scenario('rate_only', 'Device that only shares a heart rate', 'recorded', 'Shown as "not assessed", never as stable', source='recorded', seconds=15)
def _(r: Run):
    w = r.wearer('heart_rate:0')
    d = r.wait('Readings arrive', lambda: (lambda d: d['vitals']['bpm'] and d)(r.lab.device(w.device_id)), 30, lambda d: f"{d['vitals']['bpm']:.0f} bpm")
    r.check('Not assessed', d['state']['ml_health_state'] == 'NOT_ASSESSED', d['state']['ml_health_state'])
    r.check('No risk number is shown', d['state']['risk'] is None)


# ─── health states: injected signals ─────────────────────────────────────────

def _injected(id: str, title: str, expected: str, state: str, preset: str, body_s: float, recording: str = 'band:1', seconds: int = 60):
    @scenario(id, title, 'injected', expected, source='injected', seconds=seconds)
    def _(r: Run):
        w = r.wearer(recording)
        r.settle(w)
        r.check('No alert before the injection', not r.lab.alerts(w.device_id))
        r.preset(w, preset)
        r.alarm(w, state, body_s)


_injected('cardiac_arrest', 'Heart stops', 'Cardiac arrest alert about 10 s after the last beat', 'CARDIAC_ARREST', 'cardiac_arrest', 60, seconds=30)
_injected('fast_rhythm', 'Very fast, irregular heartbeat', 'Cardiac alert from the rhythm model and the rate together', 'CARDIAC_ARREST', 'fast_rhythm', 150, seconds=30)
_injected('oxygen_drop', 'Oxygen falls', 'Aspiration / hypoxia alert', 'ASPIRATION_HYPOXIA', 'low_oxygen', 120, seconds=30)
_injected('blood_loss', 'Blood-loss shock', 'Haemorrhagic shock alert: fast rising pulse at rest, cooling skin, sweating', 'HEMORRHAGIC_SHOCK', 'blood_loss', 420, seconds=60)
_injected('trapped', 'Trapped without a fall', 'Crush / entrapment alert after 5 minutes still with a racing heart', 'CRUSH_ENTRAPMENT', 'trapped', 420, seconds=60)
_injected('hypothermia', 'Cold water', 'Hypothermia alert: skin below 32 °C and falling, in water', 'HYPOTHERMIA_RISK', 'hypothermia', 420, seconds=60)


@scenario('drowning', 'Under water, oxygen falls', 'injected', 'Hypoxia alert with the higher risk for a submerged wearer', source='injected', seconds=30)
def _(r: Run):
    w = r.wearer('band:1')
    r.settle(w)
    r.preset(w, 'drowning')
    r.alarm(w, 'ASPIRATION_HYPOXIA', 120)
    r.wait('Recognised as submerged', lambda: any(s['risk'] >= 0.94 for s in r.lab.call('GET', f'/devices/{w.device_id}/states')), 10)


@scenario('fall_trapped', 'Fall, then trapped', 'injected', 'First the fall alert, then crush / entrapment', source='injected', seconds=45)
def _(r: Run):
    w = r.wearer('band_fall:0')
    r.wait('The recorded fall has happened', lambda: w.sent > w.rec['event'] + 4, 40)
    r.preset(w, 'trapped')
    r.alarm(w, 'CONCUSSIVE_STASIS', 120)
    r.alarm(w, 'CRUSH_ENTRAPMENT', 300)


@scenario('panic', 'Panic without injury', 'injected', 'Elevated stress as advice only: no alert, no paging', source='injected', seconds=50)
def _(r: Run):
    w = r.wearer('band:1')
    r.settle(w)
    r.preset(w, 'stress')
    r.wait('State "elevated stress"', lambda: any(s['state'] == 'ELEVATED_STRESS' for s in r.lab.call('GET', f'/devices/{w.device_id}/states')), 60)
    r.check('No alert was raised', not r.lab.alerts(w.device_id))


# ─── must stay quiet ─────────────────────────────────────────────────────────

@scenario('ordinary', 'Ordinary stress study session', 'quiet', 'Ten minutes of a real person without an alarm', source='recorded', seconds=65)
def _(r: Run):
    r.quiet(r.wearer('band:1'), 600)


@scenario('gets_up', 'Falls, then gets up and moves', 'quiet', 'No alarm: the wearer is not lying still', source='injected', seconds=30)
def _(r: Run):
    w = r.wearer('band_fall:0', speed=4)
    r.wait('The recorded fall has happened', lambda: w.sent > w.rec['event'] + 2, 60)
    w.inject({'moving': True}, 0)
    r.say('Injected: moving about')
    r.quiet(w, 120)


@scenario('band_off', 'Band taken off while moving', 'quiet', 'No cardiac alarm, and the sensor fault is shown', source='injected', seconds=35)
def _(r: Run):
    w = r.wearer('band:1')
    r.settle(w)
    r.preset(w, 'band_off')
    r.quiet(w, 120)
    ev = r.lab.device(w.device_id)['state']['evidence']
    r.check('Staff see the sensor fault', any('SENSOR_FAULT' in e for e in ev), '; '.join(ev)[:80])


@scenario('low_battery', 'No heartbeat, but the battery is low', 'quiet', 'Cardiac rule held back: a dying battery looks the same', source='injected', seconds=35)
def _(r: Run):
    w = r.wearer('band:1')
    r.settle(w)
    r.preset(w, 'low_battery')
    r.quiet(w, 120)
    ev = r.lab.device(w.device_id)['state']['evidence']
    r.check('Staff see the sensor fault', any('SENSOR_FAULT' in e for e in ev), '; '.join(ev)[:80])


@scenario('dead_sensors', 'Every body sensor fails', 'quiet', 'Shown as "not assessed", not as stable', source='injected', seconds=35)
def _(r: Run):
    w = r.wearer('band:1')
    r.settle(w)
    w.inject({'sensors_off': True}, 0)
    r.say('Injected: all body sensors dead')
    r.wait('Not assessed', lambda: r.lab.device(w.device_id)['state']['ml_health_state'] == 'NOT_ASSESSED', 30)


# ─── requests for help ───────────────────────────────────────────────────────

@scenario('web_form', 'Request through the public form', 'request', 'Reference number, a priority with reasons, tracking for the caller', lane='desk', seconds=5)
def _(r: Run):
    out = r.lab.web_request(people_to_rescue=4, people_injured=2, age=72, vulnerabilities={'elderly': True}, water_availability='critical')
    d = r.lab.sos(out['reference_id'])
    r.check('The priority has reasons', len(d['priority_reasons']) >= 4, f"P{d['priority']}: {', '.join(d['priority_reasons'])}")
    t = r.lab.http.get(f"/api/v1/sos/track/{out['reference_id']}", params={'token': out['tracking_token']})
    r.check('The caller can follow it', t.status_code == 200 and t.json()['reference_id'] == out['reference_id'])
    r.check('Nobody can with a wrong code', r.lab.http.get(f"/api/v1/sos/track/{out['reference_id']}", params={'token': 'x' * 24}).status_code == 404)


@scenario('sms_request', 'Request by SMS', 'request', 'Free text becomes a request, and the sender gets an answer', lane='desk', seconds=5)
def _(r: Run):
    lat, lng = r.lab.place()
    out = r.lab.sms(f'SOS {lat:.4f},{lng:.4f} P3 I1 Tflood elderly, first floor near the temple')
    d = r.lab.sos(out['reference_id'])
    r.check('3 people, 1 injured, flood, elderly', d['people_to_rescue'] == 3 and d['people_injured'] == 1 and d['emergency_type'] == 'flood' and d['vulnerabilities'].get('elderly'))
    r.check('The answer names the request', out['reference_id'] in out['reply'], out['reply'][:60])


@scenario('sos_button', 'SOS button on the band', 'request', 'One request at the band\'s position, however often it repeats', lane='desk', source='recorded', seconds=15)
def _(r: Run):
    w = r.wearer('band:1')
    r.wait('Readings arrive', lambda: w.sent > 5, 20)
    w.press_sos()
    ref = r.wait('The band gets its confirmation', lambda: w.sos_ref, 20)
    d = r.lab.sos(ref)
    r.check('At least P2, linked to the band', d['priority'] <= 2 and d['device_id'] == w.device_id, f"P{d['priority']}")
    r.check('Position from the band', abs(d['latitude'] - w.place[0]) < 0.001)
    r.check('Alert for the control room', r.lab.alerts(w.device_id, 'SOS_BUTTON'))


@scenario('asks_twice', 'The same person asks twice', 'request', 'Marked as a possible duplicate; no second team is sent', lane='desk', seconds=25)
def _(r: Run):
    me = {**URGENT, 'phone': f'90001{random.randint(10000, 99999)}', 'place': r.lab.place()}
    one = r.lab.web_request(**me)['reference_id']
    two = r.lab.web_request(**me)['reference_id']
    r.check('Second request linked to the first', r.lab.sos(two)['duplicate_of'] == one, f'{two} → {one}')
    r.wait('The first gets a team', lambda: r.lab.sos(one)['assigned_team'], 40, lambda t: t['name'])
    time.sleep(11)                                        # one more round of auto-dispatch
    r.check('The second does not', not r.lab.sos(two)['assigned_team'])


@scenario('resent', 'A phone sends the same form again after an outage', 'request', 'One request, the same answer', lane='desk', seconds=5)
def _(r: Run):
    key, place = f'{KEY}resent-{time.time_ns()}', r.lab.place()
    a = r.lab.web_request(key=key, place=place)
    b = r.lab.web_request(key=key, place=place)
    r.check('Same reference both times', a['reference_id'] == b['reference_id'], a['reference_id'])


@scenario('bad_input', 'Impossible or false information', 'request', 'Refused, or not trusted', lane='desk', seconds=5)
def _(r: Run):
    try:
        r.lab.web_request(people_to_rescue=1, people_injured=5)
        r.check('More injured than people is refused', False)
    except ApiFailure as e:
        r.check('More injured than people is refused', e.status == 422, str(e)[:70])
    w = r.wearer('oximeter:0', speed=1)
    r.alarm(w, 'ASPIRATION_HYPOXIA', 60)
    ref = r.lab.web_request(device_id=w.device_id)['reference_id']
    d = r.lab.sos(ref)
    r.check("Naming someone else's wearable does not raise the priority", not d['device_verified'] and not any('wearable' in x for x in d['priority_reasons']), f"P{d['priority']}")


@scenario('gets_worse', 'The person gets worse while waiting', 'request', 'The request climbs in the queue by itself', lane='desk', source='injected', seconds=45)
def _(r: Run):
    w = r.wearer('band:1')
    ref = r.lab.web_request(people_to_rescue=2, place=w.place)['reference_id']
    before = r.lab.call('POST', f'/sos/{ref}/link-device', json={'device_id': w.device_id})
    r.say(f"Request {ref} linked to the band by a dispatcher, P{before['priority']}")
    r.settle(w, 60)
    r.preset(w, 'cardiac_arrest')
    r.alarm(w, 'CARDIAC_ARREST', 60)
    d = r.wait('Priority raised', lambda: (lambda d: d['priority'] < before['priority'] and d)(r.lab.sos(ref)), 40, lambda d: f"P{before['priority']} → P{d['priority']}")
    r.check('The reason is the measured state', any('CARDIAC_ARREST' in x for x in d['priority_reasons']))


# ─── teams and routes ────────────────────────────────────────────────────────


@scenario('auto_dispatch', 'Urgent request gets a team and a route', 'dispatch', 'The quickest free team, a road route to a hospital, an arrival time', lane='desk', seconds=25)
def _(r: Run):
    out = r.lab.web_request(**URGENT)
    ref = out['reference_id']
    team = r.wait('A team is assigned without a dispatcher', lambda: r.lab.sos(ref)['assigned_team'], 40, lambda t: t['name'])
    times = r.lab.call('GET', f'/sos/{ref}/team-times')
    names = {t['id']: t['name'] for t in r.lab.call('GET', '/teams')}
    r.check('Driving times were compared', len(times) >= 2, ', '.join(f"{names[t['team_id']]} {t['minutes']:.0f} min" for t in times[:3]))
    r.wait('Road route team → caller → hospital', lambda: r.lab.raw('GET', f'/sos/{ref}/route').status_code == 200, 40)
    t = r.lab.http.get(f'/api/v1/sos/track/{ref}', params={'token': out['tracking_token']}).json()
    r.check('The caller sees the team', t['team_name'] == team['name'], team['name'])


@scenario('no_teams', 'No team is left', 'dispatch', 'Flagged as waiting; a team goes as soon as one is free', lane='desk', seconds=45)
def _(r: Run):
    r.say(f'{r.lab.teams_out()} teams taken off duty')
    ref = r.lab.web_request(**URGENT)['reference_id']
    r.wait('Request marked "awaiting resources"', lambda: r.lab.sos(ref)['awaiting_resources'], 40)
    c = r.lab.call('GET', '/dispatch/capacity')
    r.check('The operations page says so', c['status'] == 'exhausted', f"{len(c['waiting'])} waiting")
    r.lab.teams_back()
    r.say('Teams back on duty')
    r.wait('Dispatched', lambda: r.lab.sos(ref)['assigned_team'], 40, lambda t: t['name'])


def _busy_elsewhere(r: Run) -> str:
    """A minor request holding a team, then every team off duty."""
    low = r.lab.web_request(emergency_type='other')
    ref = low['reference_id']
    team = next(t for t in r.lab.call('GET', '/teams') if t['is_available'] and t['current_load'] < t['capacity'])
    r.lab.call('POST', f'/sos/{ref}/assign', json={'team_id': team['id'], 'version': r.lab.sos(ref)['version']})
    r.say(f"{team['name']} assigned to {ref}, P{low['priority']}")
    r.lab.teams_out()
    return ref


@scenario('move_team', 'The only team is on a minor case', 'dispatch', 'The move is suggested, and made only when a dispatcher agrees', lane='desk', seconds=25)
def _(r: Run):
    low = _busy_elsewhere(r)
    ref = r.lab.web_request(**URGENT)['reference_id']
    s = r.wait('Suggestion shown', lambda: [x for x in r.lab.call('GET', '/dispatch/capacity')['suggestions'] if x['for_reference_id'] == ref], 30,
               lambda v: f"{v[0]['team_name']} from {v[0]['from_reference_id']}")[0]
    r.check('Nothing moves by itself', r.lab.sos(low)['assigned_team'] and not r.lab.sos(ref)['assigned_team'])
    donor = r.lab.sos(s['from_reference_id'])
    r.lab.call('POST', f'/sos/{ref}/reallocate', json={'team_id': s['team_id'], 'from_reference_id': donor['reference_id'],
                                                      'version': r.lab.sos(ref)['version'], 'from_version': donor['version']})
    r.check('Moved after the dispatcher confirms', r.lab.sos(ref)['assigned_team'] and r.lab.sos(donor['reference_id'])['status'] == 'triaged')


@scenario('extreme', 'Every signal says a life is at immediate risk', 'dispatch', 'The one case where a team is moved at once, with the evidence written down', lane='desk', source='injected', seconds=120)
def _(r: Run):
    w = r.wearer('band:1')
    _busy_elsewhere(r)
    ref = r.lab.web_request(**{**URGENT, 'age': 75, 'vulnerabilities': {'elderly': True}}, place=w.place)['reference_id']
    r.lab.call('POST', f'/sos/{ref}/link-device', json={'device_id': w.device_id})
    r.settle(w, 60)
    r.preset(w, 'cardiac_arrest')
    r.alarm(w, 'CARDIAC_ARREST', 60)
    r.check('Not moved yet: the state must last 60 s', not r.lab.sos(ref)['assigned_team'])
    r.wait('Team moved automatically', lambda: r.lab.sos(ref)['assigned_team'], 110, lambda t: t['name'])
    ev = [h['text'] for h in r.lab.sos(ref)['history'] if h.get('text') and 'extreme' in h['text']]
    r.check('The evidence is on the timeline', ev, ev[0][-110:] if ev else '')


@scenario('two_dispatchers', 'Two dispatchers change the same request', 'dispatch', 'The second one is told, and nothing is overwritten', lane='desk', seconds=5)
def _(r: Run):
    ref = r.lab.web_request(emergency_type='other')['reference_id']
    v = r.lab.sos(ref)['version']
    r.lab.call('PATCH', f'/sos/{ref}/status', json={'status': 'triaged', 'version': v})
    second = r.lab.raw('PATCH', f'/sos/{ref}/status', json={'status': 'cancelled', 'version': v})
    r.check('Second change refused', second.status_code == 409, str(ApiFailure(second))[:70])
    r.check('The first change stands', r.lab.sos(ref)['status'] == 'triaged')


@scenario('rov_mission', 'ROV sent to a request (simulated unit)', 'dispatch', 'The unit moves towards the caller and can be called back', lane='desk', seconds=20)
def _(r: Run):
    unit = next((u for u in r.lab.call('GET', '/rov') if u['simulated'] and u['status'] == 'idle'), None)
    if unit is None:
        raise Skipped('no idle simulated unit')
    here = (unit['latitude'], unit['longitude'])
    ref = r.lab.web_request(emergency_type='flood', place=(here[0] + 0.004, here[1] - 0.004))['reference_id']
    r.lab.call('POST', f"/rov/{unit['id']}/deploy", json={'reference_id': ref})
    now = lambda: next(u for u in r.lab.call('GET', '/rov') if u['id'] == unit['id'])
    r.wait('Moving towards the caller', lambda: (now()['latitude'], now()['longitude']) != here, 20, lambda _: unit['name'])
    r.lab.call('POST', f"/rov/{unit['id']}/recall")
    r.wait('Coming back', lambda: now()['status'] in ('returning', 'idle'), 15)


# ─── faults and fallbacks ────────────────────────────────────────────────────

@scenario('lost_contact', 'The band goes silent during an alarm', 'fault', 'Lost contact alert after about 30 s', source='recorded', seconds=80)
def _(r: Run):
    w = r.wearer('band_fall:0')
    r.alarm(w, 'CONCUSSIVE_STASIS', 200)
    w.set_link(False)
    r.say('Connection cut')
    r.wait('Alert LOST_CONTACT', lambda: r.lab.alerts(w.device_id, 'LOST_CONTACT'), 75, lambda v: v[0]['evidence'][0])


@scenario('reconnect', 'The band loses its connection and comes back', 'fault', 'It keeps its readings and sends them later: none lost, none twice', source='injected', seconds=45)
def _(r: Run):
    w = r.wearer('band:1', speed=4)
    r.settle(w)
    w.set_link(False)
    r.preset(w, 'cardiac_arrest')
    r.wait('Readings pile up in the band', lambda: len(w.buffer) >= 40, 40, lambda _: f'{len(w.buffer)} frames')
    r.check('The platform knows nothing yet', not r.lab.alerts(w.device_id))
    w.set_link(True)
    r.alarm(w, 'CARDIAC_ARREST', 60)
    rows = r.lab.call('GET', f'/devices/{w.device_id}/frames', params={'limit': 1000})
    seqs = [f['seq'] for f in rows if f['boot_id'] == str(w.boot)]
    r.check('No gap and no repeat', seqs == list(range(1, len(seqs) + 1)), f'{len(seqs)} frames in order')


@scenario('bad_frames', 'Damaged readings from a band', 'fault', 'The bad frame is dropped alone, the good ones are kept', source='recorded', seconds=10)
def _(r: Run):
    w = r.wearer('band:1')
    r.wait('Readings arrive', lambda: w.sent > 5, 20)
    good = w._band_frame(900_000)
    out = r.lab.http.post('/api/v1/telemetry', headers={'X-Device-Key': w.key}, json={'frames': ['noise', {**good, 'imu': {'acc_std_g': 'abc', 'acc_max_g': 9999}}]}).json()
    r.check('Noise refused, frame kept', out['rejected'] == 1 and out['accepted'] == 1)
    r.check('A stolen or wrong key is refused', r.lab.http.post('/api/v1/telemetry', headers={'X-Device-Key': 'tdk_wrong'}, json={'frames': [good]}).status_code == 401)


@scenario('server_crash', 'The server is killed and started again', 'fault', 'Requests are still there, and the band delivers what it kept', lane='server', source='injected', seconds=60)
def _(r: Run):
    ref = r.lab.web_request(**URGENT)['reference_id']
    w = r.wearer('band:1', speed=4)
    r.wait('Readings arrive', lambda: w.sent > 20, 30)
    r.server.kill()
    r.say('Server process killed')
    r.wait('The band keeps its readings', lambda: len(w.buffer) >= 10, 30, lambda _: f'{len(w.buffer)} frames')
    r.server.start()
    r.say('Server started again')
    r.wait('Backlog delivered', lambda: not w.error and len(w.buffer) < 5, 40)
    r.check('The request is still there', r.lab.sos(ref)['reference_id'] == ref, ref)
    seqs = [f['seq'] for f in r.lab.call('GET', f'/devices/{w.device_id}/frames', params={'limit': 1000})]
    r.check('No reading lost', seqs == list(range(1, len(seqs) + 1)), f'{len(seqs)} frames in order')
    r.settle(w, (len(seqs) + 100) * 1.5)
    r.preset(w, 'cardiac_arrest')
    r.alarm(w, 'CARDIAC_ARREST', 60)


@scenario('database_busy', 'The database cannot be written', 'fault', 'A clear "try again" instead of a lost request; the retry works', lane='server', seconds=30)
def _(r: Run):
    key, place = f'{KEY}busy-{time.time_ns()}', r.lab.place()
    with r.server.locked_database():
        r.say('Database locked by another program')
        try:
            r.lab.web_request(key=key, place=place)
            r.check('The caller is not told it worked', False)
        except ApiFailure as e:
            r.check('The caller is not told it worked', e.status == 503, str(e)[:80])
    r.check('The retry is accepted', r.lab.web_request(key=key, place=place)['reference_id'])


@scenario('no_models', 'The health models cannot be loaded', 'fault', 'Requests, teams and readings go on; the state is "unknown", not "stable"', lane='server', source='recorded', seconds=30)
def _(r: Run):
    r.server.restart(TRIDENT_ML_ENABLED='false')
    r.say('Server started without the health models')
    w = r.wearer('band:1')
    d = r.wait('Readings are stored', lambda: (lambda d: d['vitals']['bpm'] and d)(r.lab.device(w.device_id)), 30)
    r.wait('State unknown', lambda: r.lab.device(w.device_id)['state']['ml_health_state'] == 'UNKNOWN', 10)
    r.check('Requests still work', r.lab.web_request()['reference_id'])


@scenario('no_internet', 'The control room loses the internet', 'fault', 'The last weather stays, with its age; everything else goes on', lane='server', seconds=40)
def _(r: Run):
    dead = 'http://127.0.0.1:9'
    r.server.restart(HTTPS_PROXY=dead, HTTP_PROXY=dead, https_proxy=dead, http_proxy=dead, NO_PROXY='127.0.0.1,localhost')
    r.say('Server started with no way out to the internet')
    c = r.wait('Weather still shown', lambda: (lambda x: x.json() if x.status_code == 200 else None)(r.lab.raw('GET', '/weather/current')), 60)
    r.check('It says where the values come from and when', c.get('observed_at') and c.get('source') != 'open-meteo', f"{c.get('source')}, {c.get('observed_at')}, stale: {c.get('stale')}")
    r.check('A forecast is still made', r.lab.call('GET', '/weather/forecast')['horizon'])
    ref = r.lab.web_request(**URGENT)['reference_id']
    r.wait('Teams are still sent', lambda: r.lab.sos(ref)['assigned_team'], 40, lambda t: t['name'])


# ─── weather and past floods ─────────────────────────────────────────────────

@scenario('live_weather', "Today's weather and forecast", 'world', 'Live values and a 48 h forecast with a range', seconds=20)
def _(r: Run):
    c = r.wait('Weather loaded', lambda: (lambda x: x.json() if x.status_code == 200 else None)(r.lab.raw('GET', '/weather/current')), 60)
    r.check('Live, not stored', c.get('source') == 'open-meteo' and not c['stale'], f"{c['temp_c']:.1f} °C, observed {c['observed_at']}")
    h = r.lab.call('GET', '/weather/forecast')['horizon']
    r.check('48 hours, each with a low, middle and high value', len(h) == 48 and all(x['temp_c']['p10'] <= x['temp_c']['p50'] <= x['temp_c']['p90'] for x in h))


def _flood(year: int):
    @scenario(f'flood_{year}', f'The {year} flood, at its busiest hour', 'world', 'Forecast from the records of that day, and rescue routes that avoid flooded roads', source='recorded', seconds=30)
    def _(r: Run):
        ev = next(e for e in r.lab.call('GET', '/replay/events') if str(year) in e['start'])
        f = r.lab.call('GET', f"/replay/{ev['id']}", params={'at': ev['peak_at']})
        r.say(f"{ev['title']}, {ev['peak_at']}: {f['current']['rain_mm']} mm recorded that hour")
        reqs = f['requests']
        moved = [q for q in reqs if q.get('route') and q['route'].get('rerouted')]
        r.check('Requests are being handled', reqs, f'{len(reqs)} open')
        r.check('At least one route avoids a flooded road', moved, f'{len(moved)} of {len(reqs)} rerouted')


for _y in (2015, 2021, 2023):
    _flood(_y)
