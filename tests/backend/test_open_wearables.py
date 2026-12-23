"""Wearables other than the band: open-format ingest, honest states, SOS from the page, Google Health."""

import json
import time
from datetime import timedelta
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from .conftest import auth

FORMAT = 'trident.open/1'


def register(client, device_id, kind='open'):
    r = client.post('/api/v1/devices', json={'device_id': device_id, 'label': device_id.lower(), 'kind': kind},
                    headers=auth(client, 'admin'))
    assert r.status_code == 201, r.text
    return {'X-Device-Key': r.json()['api_key']}


def steps(n, ago=0):
    """Start times (ms) of the last n closed 1.5 s steps, `ago` seconds back."""
    last = int((time.time() - ago) // 1.5) - 1
    return [(last - n + 1 + i) * 1500 for i in range(n)]


def post(client, key, samples=(), **extra):
    r = client.post('/api/v1/telemetry/open', json={'format': FORMAT, 'samples': list(samples), **extra}, headers=key)
    assert r.status_code == 200, r.text
    return r.json()


def device(client, device_id):
    return next(d for d in client.get('/api/v1/devices', headers=auth(client, 'dispatcher')).json()
                if d['device_id'] == device_id)


def hr(t, v=72):
    return {'type': 'heart_rate', 't': t, 'value': v}


def test_heart_rate_only_device(client):
    key = register(client, 'O-HR')
    d = device(client, 'O-HR')
    assert d['kind'] == 'open' and d['state']['ml_health_state'] == 'NOT_ASSESSED' and d['state']['risk'] is None
    batch = [hr(t) for t in steps(20)]
    out = post(client, key, batch, session_id='a', device={'vendor': 'WHOOP', 'model': 'x' * 200, 'interval_s': 1, 'z': 1})
    assert (out['accepted'], out['duplicates'], out['samples']['used']) == (20, 0, 20)
    assert out['state'] == {'ml_health_state': 'NOT_ASSESSED', 'ml_risk_score': None, 'alert_level': 'none'}
    assert post(client, key, batch, session_id='a')['duplicates'] == 20
    d = device(client, 'O-HR')
    assert d['online'] and d['vitals']['bpm'] == 72 and d['checks'] == []
    assert d['source'] == {'vendor': 'WHOOP', 'model': 'x' * 64, 'interval_s': 1}


def test_signals_at_different_rates_are_shown_together_until_they_are_old(client):
    key = register(client, 'O-MIX')
    t = steps(100)
    post(client, key, [{'type': 'location', 't': t[0], 'lat': 13.01, 'lng': 80.24, 'accuracy_m': 12},
                       {'type': 'battery', 't': t[0], 'value': 64}, {'type': 'spo2', 't': t[2], 'value': 97},
                       {'type': 'skin_temperature', 't': t[95], 'value': 33}] + [hr(x) for x in t])
    d = device(client, 'O-MIX')
    assert d['location'] == {'lat': 13.01, 'lng': 80.24} and d['accuracy_m'] == 12 and d['battery_pct'] == 64
    assert d['vitals']['bpm'] == 72 and d['vitals']['temp_skin_c'] == 33
    assert d['vitals']['spo2'] is None                       # 2 minutes old: no longer the present
    assert d['seen']['lat'] == t[0] / 1000


def test_old_readings_do_not_make_a_device_online_or_raise_alarms(client):
    key = register(client, 'O-OLD')
    out = post(client, key, [{'type': 'spo2', 't': t, 'value': 75} for t in steps(60, ago=3600)])
    assert out['accepted'] == 60 and out['state']['alert_level'] == 'none'
    assert not device(client, 'O-OLD')['online']


def test_low_oxygen_raises_an_alert(client):
    key = register(client, 'O-SPO2')
    out = post(client, key, [{'type': 'spo2', 't': t, 'value': 80} for t in steps(40)])
    assert out['state']['ml_health_state'] == 'ASPIRATION_HYPOXIA' and out['state']['ml_risk_score'] > 0
    assert out['checks'] == ['ASPIRATION_HYPOXIA']
    alerts = client.get('/api/v1/alerts', headers=auth(client, 'dispatcher')).json()
    assert 'O-SPO2' in json.dumps(alerts)


def test_bands_and_open_devices_do_not_share_endpoints(client):
    band, open_ = register(client, 'B-1', 'band'), register(client, 'O-1')
    assert client.post('/api/v1/telemetry/open', json={'format': FORMAT}, headers=band).status_code == 403
    assert client.post('/api/v1/telemetry', json={'frames': []}, headers=open_).status_code == 403
    assert client.get('/api/v1/telemetry/open/me', headers=band).status_code == 403
    assert client.post('/api/v1/telemetry/open', json={'format': FORMAT}).status_code == 401
    r = client.post('/api/v1/telemetry/open', json={'format': 'other'}, headers=open_)
    assert r.status_code == 422 and FORMAT in r.json()['error']['message']
    r = client.post('/api/v1/devices/O-1/commands', json={'action': 'buzz', 'params': {'ms': 300}},
                    headers=auth(client, 'dispatcher'))
    assert r.status_code == 409


def test_sos_needs_no_readings_and_is_raised_once(client):
    key = register(client, 'O-SOS')
    press = {'press_id': 5, 'active': True}
    first = post(client, key, sos=press, session_id='a')
    again = post(client, key, sos=press, session_id='after-reload')
    assert first['sos']['press_id'] == 5 and first['sos']['reference_id'] == again['sos']['reference_id']
    disp = auth(client, 'dispatcher')
    alert = [a for a in client.get('/api/v1/alerts', headers=disp).json() if a['device_id'] == 'O-SOS']
    assert len(alert) == 1 and 'band' not in json.dumps(alert[0]).lower()
    post(client, key, sos={'press_id': 5, 'cancelled': True})
    assert not [a for a in client.get('/api/v1/alerts', headers=disp).json()
                if a['device_id'] == 'O-SOS' and a['status'] != 'resolved']


def test_offline_window_follows_the_device_and_silence_is_not_an_alert(client):
    from src.backend.app.db import utcnow, write_tx
    from src.backend.app.models import Device
    from src.backend.app.services import telemetry
    from sqlalchemy import select
    for name, interval in (('O-FAST', 1), ('O-SLOW', 300)):
        post(client, register(client, name), [hr(t) for t in steps(3)], device={'interval_s': interval})
        with write_tx() as s:
            s.scalar(select(Device).where(Device.device_id == name)).last_seen = utcnow() - timedelta(seconds=200)
    telemetry.mark_offline(30)
    assert not device(client, 'O-FAST')['online'] and device(client, 'O-SLOW')['online']
    assert 'O-FAST' not in client.get('/api/v1/alerts', headers=auth(client, 'dispatcher')).text


# ─── Google Health ───────────────────────────────────────────────────────────

class Google:
    """Stand-in for Google's token and heart-rate endpoints."""

    def __init__(self):
        from src.backend.app.services import google_health as g
        self.g, self.points, self.revoked, self.refused, self.queries = g, [], [], False, []
        self.scope = g.SCOPE

    def __call__(self, req: httpx.Request) -> httpx.Response:
        url = str(req.url).split('?')[0]
        form = {k: v[0] for k, v in parse_qs(req.content.decode()).items()}
        if url == self.g.TOKEN_URL:
            assert form['client_id'] == 'cid' and form['client_secret'] == 'secret'
            if self.refused or form.get('code') == 'bad-code':
                return httpx.Response(400, json={'error': 'invalid_grant'})
            return httpx.Response(200, json={'access_token': 'at', 'refresh_token': 'rt', 'scope': self.scope})
        if url == self.g.REVOKE_URL:
            self.revoked.append(form['token'])
            return httpx.Response(200)
        assert url == self.g.POINTS_URL and req.headers['authorization'] == 'Bearer at'
        self.queries.append(dict(req.url.params))
        page = int(req.url.params.get('pageToken', 0))
        body = {'dataPoints': self.points[page:page + 100]}
        if page + 100 < len(self.points):
            body['nextPageToken'] = str(page + 100)
        return httpx.Response(200, json=body)


@pytest.fixture
def google(client, monkeypatch):
    import dataclasses
    from src.backend.app import config
    from src.backend.app.services import google_health
    fake = Google()
    settings = dataclasses.replace(config.get_settings(), google_client_id='cid', google_client_secret='secret',
                                   public_url='https://trident.example')
    monkeypatch.setattr(google_health, 'get_settings', lambda: settings)
    monkeypatch.setattr(google_health, '_client', lambda: httpx.Client(transport=httpx.MockTransport(fake)))
    return fake


def point(ms, bpm):
    t = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(ms / 1000))
    return {'heartRate': {'sampleTime': {'physicalTime': t}, 'beatsPerMinute': str(bpm)}}


def test_google_health_is_off_until_configured(client):
    key = register(client, 'O-GOFF')
    assert client.get('/api/v1/telemetry/open/me', headers=key).json()['google_health']['enabled'] is False
    assert client.post('/api/v1/telemetry/open/google/start', headers=key).status_code == 503


def test_google_health_link_sync_and_unlink(client, google):
    from src.backend.app.db import read_session
    from src.backend.app.models import WearableLink
    key = register(client, 'O-GOOG')
    start = client.post('/api/v1/telemetry/open/google/start', headers=key).json()
    q = parse_qs(urlparse(start['url']).query)
    assert q['redirect_uri'] == ['https://trident.example/connect'] and q['state'] == [start['state']]
    assert q['access_type'] == ['offline'] and 'secret' not in start['url']
    google.points = [point(t, 60 + i % 5) for i, t in enumerate(reversed(steps(250, ago=300)))]
    me = client.post('/api/v1/telemetry/open/google/finish', json={'code': 'good-code'}, headers=key).json()
    assert me['google_health']['linked'] and me['google_health']['synced_to']
    assert len(google.queries) == 3 and google.queries[0]['filter'].endswith('Z"')
    with read_session() as s:
        assert 'rt' != s.get(WearableLink, 'O-GOOG').refresh_token
    d = device(client, 'O-GOOG')
    assert d['vitals']['bpm'] and d['state']['ml_health_state'] == 'NOT_ASSESSED' and d['online']
    assert google.g.sync('O-GOOG') == 0                      # the same points again: nothing new
    google.points.insert(0, point(steps(1)[0], 99))
    assert google.g.sync('O-GOOG') == 1 and device(client, 'O-GOOG')['vitals']['bpm'] == 99
    google.refused = True
    assert '0 failed' in google.g.sync_all()
    assert 'Sign in again' in client.get('/api/v1/telemetry/open/me', headers=key).json()['google_health']['error']
    assert client.delete('/api/v1/telemetry/open/google', headers=key).status_code == 204
    assert google.revoked == ['rt']


def test_google_health_refusals_link_nothing(client, google):
    key = register(client, 'O-GNO')
    r = client.post('/api/v1/telemetry/open/google/finish', json={'code': 'bad-code'}, headers=key)
    assert r.status_code == 400 and r.json()['error']['code'] == 'google_refused'
    google.scope = 'openid'
    r = client.post('/api/v1/telemetry/open/google/finish', json={'code': 'good-code'}, headers=key)
    assert r.status_code == 400 and r.json()['error']['code'] == 'google_scope_missing'
    assert not client.get('/api/v1/telemetry/open/me', headers=key).json()['google_health']['linked']
