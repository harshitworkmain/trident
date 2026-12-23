"""Demo control: keeps one demo laboratory (app/demo) running inside this server for the console page.

The laboratory talks to this server over its own HTTP port with the signed-in admin's token, so a demo wearer or
caller takes the same way in as a real one. Admin only and never in production (api/routes.py). Demo devices are
named DEMO-..., demo requests carry the laboratory's idempotency key; `end` deletes exactly those.
"""

from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, List, Optional

from sqlalchemy import delete, select, update

from ..audit import audit
from ..db import read_session, utcnow, write_tx
from ..demo.inject import NUMBERS, PRESETS, SWITCHES
from ..demo.lab import KEY, PREFIX, SPEEDS, ApiFailure, Lab, catalogue
from ..demo.scenarios import GROUPS, SCENARIOS, Run, execute
from ..errors import AppError, Conflict, NotFound
from ..models import (Alert, Device, DeviceCommand, DeviceState, IdempotencyKey, ROVUnit, SOSEvent, SOSRequest, Team,
                      TelemetryFrame)
from ..realtime import HUB

logger = logging.getLogger('trident.demo')
MAX_WEARERS = 8
PARALLEL = 4
ACTIVE = ('assigned', 'en_route', 'on_scene')


def _guard(fn, *args, **kw):
    """Turn the laboratory's problems into API answers."""
    try:
        return fn(*args, **kw)
    except ValueError as e:
        raise AppError(str(e), status=422, code='validation_error')
    except ApiFailure as e:
        raise AppError(e.message, status=e.status if 400 <= e.status < 500 else 502, code='demo_step_refused')


class Demo:
    def __init__(self):
        self.lab: Optional[Lab] = None
        self.lock = threading.Lock()
        self.count = 0
        self.last_caller: dict = {}
        self.runs: Dict[str, Run] = {}
        self.pools: Dict[str, ThreadPoolExecutor] = {}
        self.watched = 0.0

    def attach(self, server, token: str) -> None:
        with self.lock:
            if self.lab is None:
                host, port = server or ('127.0.0.1', 8000)
                self.lab = Lab(f"http://{'127.0.0.1' if host in ('0.0.0.0', '::', 'localhost') else f'[{host}]' if ':' in host else host}:{port}")
            self.lab.token = token                         # the newest one: tokens live 15 minutes
            for r in self.runs.values():
                if r.status == 'running' and r.lab is not None:
                    r.lab.token = token

    # ─── what the page shows ────────────────────────────────────────────────

    def options(self) -> dict:
        return {'recordings': catalogue(), 'speeds': SPEEDS, 'max_wearers': MAX_WEARERS,
                'numbers': [{'id': k, 'min': lo, 'max': hi, 'start': start, 'label': label, 'unit': unit}
                            for k, (lo, hi, start, label, unit) in NUMBERS.items()],
                'switches': [{'id': k, 'label': v} for k, v in SWITCHES.items()],
                'presets': [{'id': k, 'label': label, 'signals': sig, 'ramp_s': ramp} for k, (label, sig, ramp) in PRESETS.items()],
                'groups': [{'id': k, 'title': v} for k, v in GROUPS.items()],
                'scenarios': [{'id': s.id, 'title': s.title, 'group': s.group, 'expected': s.expected, 'source': s.source,
                               'seconds': s.seconds, 'script_only': s.lane == 'server'} for s in SCENARIOS.values()]}

    def view(self) -> dict:
        lab = self.lab
        with self.lock:
            due = time.monotonic() - self.watched > 1.5
            if due:
                self.watched = time.monotonic()
        if due and (lab.wearers or lab.refs):
            try:
                lab.watch()
            except Exception as e:                         # a busy moment must not blank the page
                logger.warning('demo watch: %s', e)
        logs = [e for x in [lab, *(r.lab for r in self.runs.values() if r.lab is not None)] for e in list(x.entries)]
        logs.sort(key=lambda e: e['at'])
        with read_session() as s:
            left = s.scalar(select(Device.id).where(Device.device_id.startswith(PREFIX)).limit(1)) is not None or bool(_refs(s))
            teams = s.scalars(select(Team)).all()
            on_duty, total = sum(t.is_available for t in teams), len(teams)
        return {'wearers': [w.view() for w in lab.wearers.values()], 'log': logs[-150:], 'has_data': left,
                'teams': {'on_duty': on_duty, 'total': total, 'taken_off': len(lab.teams_off)},
                'runs': {k: {'status': r.status, 'lines': r.lines, 'seconds': round((r.ended or time.time()) - r.started, 1)
                             if r.status != 'waiting' else 0} for k, r in self.runs.items()}}

    # ─── what the operator does ─────────────────────────────────────────────

    def _wearer(self, device_id: str):
        w = self.lab.wearers.get(device_id)
        if w is None:
            raise NotFound(f'No demo wearer {device_id}')
        return w

    def add(self, recording: str, speed: int, with_request: bool) -> dict:
        if recording not in {r['id'] for r in catalogue()}:
            raise AppError('Unknown recording', status=422, code='validation_error')
        with self.lock:
            if len(self.lab.wearers) >= MAX_WEARERS:
                raise Conflict(f'At most {MAX_WEARERS} demo wearers at a time')
            self.count += 1
            name = f'P{self.count}'
        w = _guard(self.lab.add, name, recording, speed)
        if with_request:
            ref = _guard(self.lab.web_request, name=f'Demo wearer {name}', place=w.place, people_to_rescue=2)['reference_id']
            _guard(self.lab.call, 'POST', f'/sos/{ref}/link-device', json={'device_id': w.device_id})
            w.sos_ref = ref
        return w.view()

    def change(self, device_id: str, c: dict) -> dict:
        w = self._wearer(device_id)
        if c.get('signals') is not None:
            _guard(w.inject, c['signals'], c.get('ramp_s', 60))
        if c.get('link') is not None:
            w.set_link(c['link'])
        if c.get('sos'):
            w.press_sos()
        return w.view()

    def remove(self, device_id: str) -> None:
        self._wearer(device_id)
        self.lab.remove(device_id)
        self.lab.log('input', device_id, 'wearer stopped')

    def request(self, c: dict) -> dict:
        if c.get('sms'):
            return _guard(self.lab.sms, c['sms'])
        if c.pop('repeat', False) and self.last_caller:
            return _guard(self.lab.web_request, **self.last_caller)
        supplies = c.pop('supplies', 'adequate')
        vul = {k: True for k in ('elderly', 'children') if c.pop(k, False)}
        body = {**c, 'food_availability': supplies, 'water_availability': supplies, 'vulnerabilities': vul,
                'phone': f'90002{int(time.time() * 1000) % 100000:05d}', 'place': self.lab.place()}
        out = _guard(self.lab.web_request, **body)
        self.last_caller = body
        return out

    def teams(self, on_duty: bool) -> dict:
        if not on_duty:
            _guard(self.lab.teams_out)
        else:
            _guard(self.lab.teams_back)
        return self.view()['teams']

    # ─── scenarios ──────────────────────────────────────────────────────────

    def start(self, ids: List[str], speed: int) -> dict:
        bad = [i for i in ids if i not in SCENARIOS or SCENARIOS[i].lane == 'server']
        if bad:
            raise AppError(f"Cannot run here: {', '.join(bad)}", status=422, code='validation_error')
        with self.lock:
            busy = [i for i in ids if i in self.runs and self.runs[i].status in ('waiting', 'running')]
            if busy:
                raise Conflict(f"Already running: {', '.join(busy)}")
            if not self.pools:
                self.pools = {'health': ThreadPoolExecutor(PARALLEL, 'demo-health'), 'desk': ThreadPoolExecutor(1, 'demo-desk')}
            for i in ids:
                s = SCENARIOS[i]
                r = self.runs[i] = Run(s, Lab(self.lab.api, self.lab.token), speed, status='waiting')
                self.pools[s.lane].submit(self._execute, r)
        return {'started': ids}

    def _execute(self, r: Run) -> None:
        if r.cancelled:
            r.status, r.ended = 'skipped', time.time()
            return
        r.lab.token, r.status, r.started = self.lab.token, 'running', time.time()
        execute(r.scenario, r.lab, r.speed, run=r)
        try:
            r.lab.stop()
        except Exception as e:
            r.say(f'Clean-up problem: {e}')

    def cancel(self) -> dict:
        n = 0
        for r in list(self.runs.values()):
            if r.status in ('waiting', 'running'):
                r.cancelled = True
                n += 1
        return {'stopping': n}

    def end(self, actor: str) -> dict:
        """Stop everything, give the teams back and delete the demo's records."""
        self.cancel()
        until = time.time() + 45
        while any(r.status in ('waiting', 'running') for r in list(self.runs.values())) and time.time() < until:
            time.sleep(0.2)
        if any(r.status == 'running' for r in self.runs.values()):
            raise Conflict('A scenario is still finishing; try again in a moment')
        _guard(self.lab.stop)
        out = purge(actor)
        with self.lock:
            self.runs, self.last_caller, self.count = {}, {}, 0
            self.lab.entries.clear()
        return out


def _refs(s) -> List[str]:
    """Reference ids of the requests this laboratory made, found by the idempotency key they were sent with."""
    keys = [f'sos:web:{KEY}', f'sos:sms:sms:{KEY}', f'sos:wearable:wsos:{PREFIX}']
    return [k.response['reference_id'] for p in keys
            for k in s.scalars(select(IdempotencyKey).where(IdempotencyKey.key.startswith(p, autoescape=True))).all()
            if (k.response or {}).get('reference_id')]


def purge(actor: str) -> dict:
    gone = []
    with write_tx() as s:
        refs = _refs(s)
        rows = s.scalars(select(SOSRequest).where(SOSRequest.reference_id.in_(refs))).all()
        ids = [r.id for r in rows]
        for r in rows:
            if r.assigned_team_id and r.status in ACTIVE:
                s.execute(update(Team).where(Team.id == r.assigned_team_id, Team.current_load > 0).values(current_load=Team.current_load - 1))
        devices = s.scalars(select(Device.device_id).where(Device.device_id.startswith(PREFIX))).all()
        # a real request that a dispatcher linked to a demo band keeps existing, without the link
        s.execute(update(SOSRequest).where(SOSRequest.device_id.in_(devices), SOSRequest.id.notin_(ids)).values(device_id=None, device_verified=False))
        s.execute(update(SOSRequest).where(SOSRequest.duplicate_of.in_(refs), SOSRequest.id.notin_(ids)).values(duplicate_of=None))
        s.execute(update(ROVUnit).where(ROVUnit.mission_sos_id.in_(ids)).values(mission_sos_id=None))
        s.execute(delete(Alert).where(Alert.device_id.in_(devices)))
        s.execute(update(Alert).where(Alert.sos_id.in_(ids)).values(sos_id=None))
        s.execute(delete(SOSEvent).where(SOSEvent.sos_id.in_(ids)))
        s.execute(delete(SOSRequest).where(SOSRequest.id.in_(ids)))
        for model in (TelemetryFrame, DeviceState, DeviceCommand, Device):
            s.execute(delete(model).where(model.device_id.in_(devices)))
        for p in (f'sos:web:{KEY}', f'sos:sms:sms:{KEY}', f'sos:wearable:wsos:{PREFIX}', f'wsos-cancel:{PREFIX}'):
            s.execute(delete(IdempotencyKey).where(IdempotencyKey.key.startswith(p, autoescape=True)))
        gone = [len(ids), len(devices)]
        audit(s, actor, 'demo.end', 'demo', {'requests': gone[0], 'devices': gone[1]})
    HUB.publish('system', {'event': 'demo_ended', 'at': utcnow().isoformat() + 'Z'})
    return {'requests': gone[0], 'devices': gone[1]}


DEMO = Demo()
