"""Demo control: the laboratory's wearers and callers use the public API, the page is admin only, and ending a demo
removes its records and nothing else. The scenarios themselves run in tools/demo.py on a real server."""

import math
import time

import pytest

from src.backend.app.demo.inject import PRESETS, Injector, check
from src.backend.app.demo.lab import Lab, catalogue
from src.backend.app.demo.scenarios import GROUPS, SCENARIOS
from tests.backend.conftest import SOS_BODY, auth


def test_injected_numbers_move_gradually_and_beats_agree_with_the_rate():
    inj = Injector(seed=1)
    base = {'ppg_bpm': 70.0, 'ppg_spo2': 97.0, 'temp_skin_c': 34.0, 'eda_us': 2.0, 'imu_acc_std_g': 0.02, 'power_batt_v': 4.0}
    inj.apply(0.0, dict(base), [850, 860])
    inj.set({'spo2': 85, 'hr': 120}, 60)
    seen = [inj.apply(1.5 * i, dict(base), [850, 860]) for i in range(1, 80)]
    spo2 = [v['ppg_spo2'] for v, _ in seen]
    assert 90 < spo2[15] < 97 and abs(spo2[-1] - 85) < 1.5
    v, rr = seen[-1]
    assert abs(v['ppg_bpm'] - 120) < 6 and all(400 < x < 620 for x in rr)
    inj.set({'no_beats': True}, 0)
    v, rr = inj.apply(200.0, dict(base), [850])
    assert rr == [] and (not math.isfinite(v['ppg_bpm']) or v['ppg_bpm'] == 0)


def test_unknown_or_impossible_signals_are_refused():
    for bad in ({'hr': 900}, {'magic': 1}, {'still': 'yes'}):
        with pytest.raises(ValueError):
            check(bad)
    for _, signals, _ in PRESETS.values():
        check(signals)


def test_scenarios_and_recordings_are_described():
    assert {s.group for s in SCENARIOS.values()} == set(GROUPS)
    assert all(s.expected and s.source in ('recorded', 'injected', 'none') for s in SCENARIOS.values())
    assert {c['kind'] for c in catalogue()} >= {'band', 'oximeter', 'strap', 'heart_rate'}


@pytest.fixture()
def demo(client):
    """The page's laboratory, with its HTTP calls going into the test app."""
    from src.backend.app.services import demo as svc
    svc.DEMO.__init__()
    lab = Lab('http://testserver', auth(client, 'admin')['Authorization'].split()[1])
    lab.http = client
    lab.client = lambda **kw: _Share(client, kw.get('headers', {}))
    svc.DEMO.lab = lab
    yield svc.DEMO
    for w in lab.wearers.values():
        w.stopped.set()


class _Share:
    """The test client behind a wearer's own headers; closing it leaves the app running."""
    def __init__(self, client, headers):
        self.client, self.headers = client, headers

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def post(self, path, json):
        return self.client.post(path, json=json, headers=self.headers)


def test_page_is_admin_only_and_off_in_production(client, demo, monkeypatch):
    assert client.get('/api/v1/demo').status_code == 401
    assert client.get('/api/v1/demo', headers=auth(client, 'dispatcher')).status_code == 403
    assert client.get('/api/v1/demo/options', headers=auth(client, 'admin')).status_code == 200
    from src.backend.app.api import routes
    from dataclasses import replace
    monkeypatch.setattr(routes, '_cfg', replace(routes._cfg, env='production'))
    assert client.get('/api/v1/demo', headers=auth(client, 'admin')).status_code == 404


def test_ending_a_demo_removes_only_demo_records(client, demo):
    h = auth(client, 'admin')
    real = client.post('/api/v1/sos', json={**SOS_BODY, 'phone': '9876511111'}, headers={'Idempotency-Key': 'real-1'}).json()['reference_id']
    load = {t['id']: t['current_load'] for t in client.get('/api/v1/teams', headers=h).json()}

    w = client.post('/api/v1/demo/wearers', headers=h, json={'recording': 'band:1', 'speed': 10, 'with_request': True})
    assert w.status_code == 201, w.text
    dev = w.json()['device_id']
    assert client.patch(f'/api/v1/demo/wearers/{dev}', headers=h, json={'signals': {'hr': 900}}).status_code == 422
    assert client.patch(f'/api/v1/demo/wearers/{dev}', headers=h, json={'signals': {'no_beats': True, 'still': True}, 'ramp_s': 0}).status_code == 200
    end = time.time() + 25
    while time.time() < end and not demo.lab.alerts(dev, 'CARDIAC_ARREST'):
        time.sleep(0.3)
    assert demo.lab.alerts(dev, 'CARDIAC_ARREST')
    ref = client.post('/api/v1/demo/requests', headers=h, json={'people_to_rescue': 2}).json()['reference_id']
    team = client.get('/api/v1/teams', headers=h).json()[0]['id']
    v = client.get(f'/api/v1/sos/{ref}', headers=h).json()['version']
    assert client.post(f'/api/v1/sos/{ref}/assign', headers=h, json={'team_id': team, 'version': v}).status_code == 200
    client.post('/api/v1/demo/teams', headers=h, json={'on_duty': False})
    assert client.get('/api/v1/demo', headers=h).json()['teams']['on_duty'] == 0

    out = client.post('/api/v1/demo/end', headers=h)
    assert out.status_code == 200 and out.json() == {'requests': 2, 'devices': 1}, out.text
    teams = client.get('/api/v1/teams', headers=h).json()
    assert all(t['is_available'] for t in teams) and {t['id']: t['current_load'] for t in teams} == load
    assert client.get(f'/api/v1/sos/{ref}', headers=h).status_code == 404
    assert client.get(f'/api/v1/sos/{real}', headers=h).status_code == 200
    assert not [d for d in client.get('/api/v1/devices', headers=h).json() if d['device_id'].startswith('DEMO-')]
    assert client.get('/api/v1/demo', headers=h).json()['has_data'] is False


def test_scenarios_that_break_the_server_do_not_run_from_the_page(client, demo):
    r = client.post('/api/v1/demo/scenarios', headers=auth(client, 'admin'), json={'ids': ['server_crash']})
    assert r.status_code == 422
