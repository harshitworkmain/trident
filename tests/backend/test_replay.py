"""Flood replay: past records through the live models, never through the live database."""

from datetime import datetime, timedelta

import pytest

from .conftest import auth


@pytest.fixture(scope='module')
def staff(client, tmp_path_factory):
    from src.backend.app.services import replay
    kept, replay.CACHE_DIR = replay.CACHE_DIR, tmp_path_factory.mktemp('replay')
    replay._scenario.cache_clear()
    from src.backend.app.services.weather import WEATHER
    from src.ml.weather.serving import WeatherService
    old = WEATHER.svc, WEATHER.error
    WEATHER.svc, WEATHER.error = WeatherService.load(), None
    yield auth(client, 'viewer')
    replay.CACHE_DIR = kept
    WEATHER.svc, WEATHER.error = old


@pytest.fixture(scope='module')
def events(client, staff):
    r = client.get('/api/v1/replay/events', headers=staff)
    assert r.status_code == 200, r.text
    return {e['id']: e for e in r.json()}


@pytest.fixture(scope='module')
def peak(client, staff, events):
    r = client.get('/api/v1/replay/2023', params={'at': events['2023']['peak_at']}, headers=staff)
    assert r.status_code == 200, r.text
    return r.json()


def test_needs_staff(client):
    assert client.get('/api/v1/replay/events').status_code == 401
    assert client.get('/api/v1/replay/2023', params={'at': '2023-12-04T00:00:00Z'}).status_code == 401


def test_events_cover_the_three_floods(events):
    assert list(events) == ['2015', '2021', '2023']
    for e in events.values():
        assert max(s['wetness'] for s in e['steps']) > 0.5 and max(s['open'] for s in e['steps']) >= 4
        assert e['peak_at'] in {s['at'] for s in e['steps']} and e['sources']


def test_peak_warns_and_reroutes(peak):
    assert ('flood_risk', 'warning') in {(h['type'], h['level']) for h in peak['forecast']['hazards']}
    assert peak['wetness'] > 0.8 and len(peak['forecast']['horizon']) == 48 == len(peak['outcome']['rain_mm'])
    moved = [r['route'] for r in peak['requests'] if r['route'] and r['route']['rerouted']]
    assert moved and any(r['normal']['flooded_m'] > r['exit']['flooded_m'] for r in moved)
    assert all(t['load'] <= t['capacity'] for t in peak['teams'])


def test_teams_follow_the_roads(peak, events):
    from src.backend.app.services import replay
    calls = [c for c in replay._scenario('2023')[-1]['calls'] if c['team']]
    assert len({round(c['minutes']) for c in calls}) > 5                      # real driving times, not a fixed delay
    for steps in (replay._scenario('2023'),):
        for h, s in enumerate(steps):
            for c in s['calls']:
                if c['status'] == 'on_scene':
                    assert (h - c['assigned']) * 60 >= c['minutes'] + replay.GET_READY_MIN
    for r in peak['requests']:
        assert (r['arrives_at'] is not None) == (r['status'] in ('assigned', 'en_route'))


def test_dry_day_is_quiet(client, staff):
    f = client.get('/api/v1/replay/2023', params={'at': '2023-12-01T06:00:00Z'}, headers=staff).json()
    assert f['requests'] == [] and f['wetness'] < 0.3


def test_model_never_sees_the_future(peak, events):
    """Changing every record after the chosen hour must not change the forecast, the roads or the callers."""
    from src.backend.app.services import replay
    at = datetime.fromisoformat(peak['at'].replace('Z', '+00:00'))
    df, rivers = replay._records('2023')
    later = df.index > at
    kept = df.loc[later].copy()
    k = next(i for i, s in enumerate(events['2023']['steps']) if s['at'] == peak['at'])
    try:
        df.loc[later, 'rain'], df.loc[later, 'temp'] = 99.0, 5.0
        replay._scenario.cache_clear()
        again = replay._build('2023', k, at)
    finally:
        df.loc[later] = kept
        replay._scenario.cache_clear()
    assert again['forecast']['horizon'] == peak['forecast']['horizon']
    assert again['requests'] == peak['requests'] and again['outcome'] != peak['outcome']


def test_live_data_is_untouched(client, staff, peak):
    sos = client.get('/api/v1/sos', headers=staff).json()
    assert not (sos['items'] if isinstance(sos, dict) else sos)
    assert client.get('/api/v1/devices', headers=staff).json() in ([], {'items': []})


def _final_states(kind):
    from src.backend.app.services import replay
    from src.backend.app.tools import recordings
    return [replay._track(kind, i)[-1]['state'] for i in range(len(recordings.load()[kind]))]


def test_recorded_people_go_through_the_real_models(client, staff):
    from src.backend.app.services import replay
    states = _final_states('oximeter')
    assert states.count('ASPIRATION_HYPOXIA') == 2 and 'LIMITED' in states      # patients 32 and 49 stay below 90 %
    assert set(_final_states('strap')) == {'NOT_ASSESSED'}
    af, regular = (replay._track('strap', i)[-1]['irregular_rhythm'] for i in (2, 3))
    assert af > 0.8 > 0.2 > regular
    notices = [any(s.get('notices') for s in replay._track('strap', i)) for i in range(6)]
    assert notices == [True, False] * 3                                    # each patient with the irregular rhythm
    band = replay._track('band', 0)                                        # healthy, but the optical beats are poor
    assert not any(s.get('notices') for s in band) and band[-1]['rhythm'] == 'unclear'


def test_watch_falls_are_not_all_caught(client, staff):
    from src.backend.app.tools import recordings
    if 'watch' not in recordings.load():
        pytest.skip('hifd.json is not in git')
    states = _final_states('watch')
    assert 0 < states.count('CONCUSSIVE_STASIS') < len(states)


def test_callers_wear_different_recordings(client, staff, events, peak):
    from src.backend.app.services import replay
    worn = {tuple(c['wearable']) for c in replay._scenario('2023')[-1]['calls'] if c['wearable']}
    assert len(worn) >= 8
    assert peak['wearables'] and all(w['source']['url'].startswith('https://') and len(w['series']['bpm']) > 20
                                     for w in peak['wearables'])


def test_simulators_play_recordings(client):
    from src.backend.app.tools import recordings, simulate, simulate_open
    assert all(len(simulate_open.playlist(k)) > 400 for k in ('oximeter', 'strap', 'heart_rate'))
    assert [s.device_id for s in simulate.scenarios()][:2] == ['W-STRESS-01', 'W-STRESS-02']
    assert {s['type'] for s in recordings.samples(simulate_open.playlist('oximeter')[5], 0)} == {'heart_rate', 'spo2'}


@pytest.mark.parametrize('path,at,status', [('1999', '2023-12-04T00:00:00Z', 404), ('2023', '2024-01-01T00:00:00Z', 422),
                                            ('2023', 'yesterday', 422)])
def test_bad_choices(client, staff, path, at, status):
    assert client.get(f'/api/v1/replay/{path}', params={'at': at}, headers=staff).status_code == status
