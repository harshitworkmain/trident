"""Rescue routes through the API: they follow live weather and flood reports, and never trust stale weather."""

from datetime import timedelta

import pytest

from .conftest import SOS_BODY, auth


def weather(api_mm, rain_mm, age_h=0.5):
    from src.backend.app.db import iso, utcnow
    from src.backend.app.services.weather import WEATHER
    WEATHER.current = {'observed_at': iso(utcnow() - timedelta(hours=age_h)), 'source': 'open-meteo', 'temp_c': 27.0}
    WEATHER.forecast = {'horizon': [], 'hazards': [{'type': 'flood_risk', 'level': 'warning'}],
                        'wetness': {'api_mm': api_mm, 'api_watch_mm': 92.1, 'api_warning_mm': 168.4,
                                    'rain_24h_mm': rain_mm, 'hours_ahead': 6}}


@pytest.fixture(autouse=True)
def reset(client):
    from src.backend.app.services.routes import ROUTER
    from src.backend.app.services.weather import WEATHER
    ROUTER.cache.clear()
    weather(5, 0)
    yield
    WEATHER.current = WEATHER.forecast = None


def submit(client, **over):
    r = client.post('/api/v1/sos', json={**SOS_BODY, 'emergency_type': 'medical', **over})
    assert r.status_code == 201, r.text
    return r.json()['reference_id']


def test_route_needs_staff(client):
    assert client.get(f'/api/v1/sos/{submit(client)}/route').status_code == 401


def test_approach_and_exit(client):
    h, ref = auth(client, 'dispatcher'), submit(client, phone='9000000001')
    before = client.get(f'/api/v1/sos/{ref}/route', headers=h).json()
    assert before['approach'] is None and before['weather_live'] is True and before['reasons'] == []
    assert before['exit']['to'] and before['exit']['flooded_m'] == 0 and len(before['exit']['points']) > 10
    assert len(before['alternatives']) == 2 and 'points' not in before['alternatives'][0]
    d = client.get(f'/api/v1/sos/{ref}', headers=h).json()
    team = next(t for t in client.get('/api/v1/teams', headers=h).json() if t['is_available'])
    assert client.post(f'/api/v1/sos/{ref}/assign', headers=h,
                       json={'team_id': team['id'], 'version': d['version']}).status_code == 200
    after = client.get(f'/api/v1/sos/{ref}/route', headers=h).json()
    assert after['approach']['distance_m'] > 0
    assert after['approach']['points'][-1] == after['exit']['points'][0]


def test_exit_follows_the_weather_and_is_announced(client):
    from src.backend.app.services import routes
    h, ref = auth(client, 'dispatcher'), submit(client, phone='9000000002')
    routes.refresh_active()
    dry = client.get(f'/api/v1/sos/{ref}/route', headers=h).json()
    assert routes.refresh_active() == 0                       # nothing changed: nothing recomputed or announced
    weather(260, 180)
    assert routes.refresh_active() >= 1
    wet = client.get(f'/api/v1/sos/{ref}/route', headers=h).json()
    assert wet['exit']['points'] != dry['exit']['points'] and wet['changed_at'] and 'exit' in wet['changed_legs']
    assert any('mm rain' in r for r in wet['reasons'])
    notes = client.get(f'/api/v1/sos/{ref}', headers=h).json()['notes']
    assert any('Route updated' in n['text'] for n in notes)


def test_stale_weather_is_not_live(client):
    from src.backend.app.services.weather import WEATHER
    h, ref = auth(client, 'dispatcher'), submit(client, phone='9000000003')
    weather(5, 0, age_h=30)
    out = client.get(f'/api/v1/sos/{ref}/route', headers=h).json()
    assert out['weather_live'] is False and out['wetness'] == 0.5 and 'precaution' in out['reasons'][0]
    assert WEATHER.stale() and WEATHER.live_hazards() == [] and WEATHER.summary()['hazards'] == []


def test_flood_report_changes_conditions(client):
    h, ref = auth(client, 'dispatcher'), submit(client, phone='9000000004')
    submit(client, phone='9000000005', emergency_type='flood', latitude=13.0085, longitude=80.2440)
    out = client.get(f'/api/v1/sos/{ref}/route', headers=h).json()
    assert any('flood report' in r for r in out['reasons'])


def test_no_route_cases(client):
    h = auth(client, 'dispatcher')
    r = client.get(f"/api/v1/sos/{submit(client, phone='9000000006', latitude=None, longitude=None)}/route", headers=h)
    assert (r.status_code, r.json()['error']['code']) == (422, 'no_location')
    r = client.get(f"/api/v1/sos/{submit(client, phone='9000000007', latitude=12.0, longitude=79.0)}/route", headers=h)
    assert (r.status_code, r.json()['error']['code']) == (422, 'no_route')
    assert client.get('/api/v1/sos/SOS-NOPE00/route', headers=h).status_code == 404


def test_weather_retries_sooner_after_a_failure(client, monkeypatch):
    import time
    from src.backend.app.services.weather import REFRESH_S, WEATHER

    class Fake:
        source = 'offline-csv'

        def fetch_observations(self, hours):
            return None

        def current(self, obs):
            return {'observed_at': '2025-01-01T00:00:00Z', 'source': self.source}

        def forecast(self, obs, hours, agencies=None):
            return {'horizon': [], 'hazards': []}

        def model_card(self):
            return {}
    svc = Fake()
    monkeypatch.setattr(WEATHER, 'svc', svc)
    monkeypatch.setattr(WEATHER, 'next_at', 0.0)
    assert WEATHER.refresh_if_due() == 'refreshed' and WEATHER.next_at - time.monotonic() < 125
    assert WEATHER.refresh_if_due() == 'not due'
    svc.source = 'open-meteo'
    WEATHER.next_at = 0.0
    assert WEATHER.refresh_if_due() == 'refreshed' and WEATHER.next_at - time.monotonic() > REFRESH_S - 5


def test_river_rise_counts_only_at_real_flows(client, monkeypatch):
    from src.backend.app.db import iso, utcnow
    from src.backend.app.services import public_data, routes

    def rivers(low, high):
        item = {'name': 'Adyar', 'forecast': [], 'history': [{'discharge_m3s': low}] * 29 + [{'discharge_m3s': high}]}
        monkeypatch.setattr(public_data, 'rivers', lambda: {'items': [item], 'fetched_at': iso(utcnow())})
    rivers(0.3, 1.5)
    assert routes.river_levels() == ((0.0, 0.0, 0.0), [])
    rivers(60, 300)
    levels, why = routes.river_levels()
    assert levels == (1.0, 0.0, 0.0) and why == ['Adyar river at 5.0x its 30-day level']
