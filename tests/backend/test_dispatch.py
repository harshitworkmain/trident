"""Team choice by driving time, arrival estimates, and SMS text that keeps its words."""

from datetime import timedelta

import pytest

from src.backend.app.services.dispatch import Candidate, best

from .conftest import SOS_BODY, auth
from .test_routes import reset, submit, weather  # noqa: F401 (reset is an autouse fixture)


def team(id, minutes, load=0, capacity=2, auto=False, distance=1.0):
    return Candidate(id, load, capacity, auto, minutes, distance)


@pytest.mark.parametrize('teams,priority,expected', [
    ([team('near but cut off', 150, distance=0.1), team('further', 25, distance=0.9)], 1, 'further'),
    ([team('busy', 20, load=1), team('idle', 40)], 2, 'idle'),
    ([team('busy', 20, load=1), team('idle far away', 90)], 2, 'busy'),
    ([team('auto', 30, auto=True), team('manual', 20)], 1, 'auto'),
    ([team('auto', 30, auto=True), team('manual', 20)], 2, 'manual'),
    ([team('auto', 150, auto=True), team('manual', 20)], 1, 'manual'),
    ([team('no road', None, distance=0.1), team('road', 90)], 1, 'road'),
    ([team('far', None, distance=0.5), team('near', None, distance=0.1)], 1, 'near'),
    ([team('full', 5, load=2), team('free', 80)], 1, 'free')])
def test_best_team(teams, priority, expected):
    assert best(teams, priority).id == expected


def test_no_free_team():
    assert best([team('full', 5, load=2)], 1) is None


def test_driving_times_match_the_route_and_need_staff(client):
    h, ref = auth(client, 'dispatcher'), submit(client, phone='9000000101')
    assert client.get(f'/api/v1/sos/{ref}/team-times').status_code == 401
    times = client.get(f'/api/v1/sos/{ref}/team-times', headers=h).json()
    teams = {t['id']: t for t in client.get('/api/v1/teams', headers=h).json()}
    assert len(times) == len(teams) and [t['minutes'] for t in times] == sorted(t['minutes'] for t in times)
    pick = next(t for t in times if teams[t['team_id']]['is_available'])
    d = client.get(f'/api/v1/sos/{ref}', headers=h).json()
    client.post(f'/api/v1/sos/{ref}/assign', headers=h, json={'team_id': pick['team_id'], 'version': d['version']})
    assert client.get(f'/api/v1/sos/{ref}/route', headers=h).json()['approach']['minutes'] == pick['minutes']


def test_caller_sees_an_arrival_estimate(client):
    from sqlalchemy import select
    from src.backend.app.db import utcnow, write_tx
    from src.backend.app.models import SOSEvent
    from src.backend.app.services import routes
    h = auth(client, 'dispatcher')
    sent = client.post('/api/v1/sos', json={**SOS_BODY, 'emergency_type': 'medical', 'phone': '9000000102'}).json()
    ref, track = sent['reference_id'], lambda: client.get(f"/api/v1/sos/track/{sent['reference_id']}",
                                                         params={'token': sent['tracking_token']}).json()
    assert track()['eta_min'] is None
    t = client.get(f'/api/v1/sos/{ref}/team-times', headers=h).json()[-1]
    d = client.get(f'/api/v1/sos/{ref}', headers=h).json()
    d = client.post(f'/api/v1/sos/{ref}/assign', headers=h, json={'team_id': t['team_id'], 'version': d['version']}).json()
    assert track()['eta_min'] is None                                # a public page never starts a route search
    routes.refresh_active()
    before = track()
    assert before['eta_from'] == 'departure' and 0 <= before['eta_min'] - t['minutes'] <= 5
    client.patch(f'/api/v1/sos/{ref}/status', headers=h, json={'status': 'en_route', 'version': d['version']})
    assert track()['eta_from'] == 'now' and track()['eta_min'] == before['eta_min']
    with write_tx() as s:
        e = s.scalars(select(SOSEvent).where(SOSEvent.status == 'en_route').order_by(SOSEvent.id.desc())).first()
        e.created_at = utcnow() - timedelta(minutes=t['minutes'] + 1)
    assert track()['eta_min'] is None                                # overdue: no number rather than a wrong one


@pytest.mark.parametrize('text,note,people,injured,etype', [
    ('SOS P3 I1 Tflood pregnant woman near T Nagar bus stand', 'pregnant woman near T Nagar bus stand', 3, 1, 'flood'),
    ('sos p 2 i 0 storm near Teynampet, inside temple', 'storm near Teynampet, inside temple', 2, 0, 'storm'),
    ('SOS people trapped in Perungudi 13.0120,80.2410', 'people trapped in Perungudi', 1, 0, 'other'),
    ('SOS P5 house at Plot P 4 Indira Nagar T: medical', 'house at Plot P 4 Indira Nagar', 5, 0, 'medical')])
def test_sms_keeps_every_word(text, note, people, injured, etype):
    from src.backend.app.services.sms import parse
    out = parse(text)
    assert (out['note'], out['people'], out['injured'], out['type']) == (note, people, injured, etype)
    assert out['vulnerabilities'].get('pregnant', False) == ('pregnant' in text)
