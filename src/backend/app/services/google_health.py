"""Google Health API: heart rate from Fitbit trackers and Pixel Watches that cannot share it live.

The wearer signs in to Google once from the /connect page. The server then reads new heart-rate points
every two minutes and passes them through the open format like any other source. The readings are as
fresh as the tracker's last sync with its phone, so this is recent history, never a live signal.

The page starts the sign-in and receives Google's answer; it checks `state` in the same browser and
hands the code over with its device key. So a stranger's link cannot attach an account to a device.

API: https://developers.google.com/health (OAuth client and test users are set up by the operator).
"""

from __future__ import annotations

import base64
import hashlib
import logging
import secrets
import time
from datetime import timedelta
from urllib.parse import urlencode

import httpx
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import select

from ..config import get_settings
from ..db import iso, read_session, utcnow, write_tx
from ..errors import AppError, Forbidden, Unavailable
from ..models import Device, WearableLink

logger = logging.getLogger('trident.google_health')
AUTH_URL = 'https://accounts.google.com/o/oauth2/v2/auth'
TOKEN_URL = 'https://oauth2.googleapis.com/token'
REVOKE_URL = 'https://oauth2.googleapis.com/revoke'
POINTS_URL = 'https://health.googleapis.com/v4/users/me/dataTypes/heart-rate/dataPoints'
SCOPE = 'https://www.googleapis.com/auth/googlehealth.health_metrics_and_measurements.readonly'
LOOKBACK = timedelta(hours=1)            # on the first sync
OVERLAP = timedelta(minutes=5)           # points can arrive out of order; repeats are dropped on storage
INTERVAL_S = 900                         # trackers sync with the phone in batches: offline after 45 min


def enabled() -> bool:
    s = get_settings()
    return bool(s.google_client_id and s.google_client_secret)


def _client() -> httpx.Client:
    return httpx.Client(timeout=15)


def _box() -> Fernet:
    key = hashlib.sha256(b'trident-google-health:' + get_settings().google_client_secret.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def _redirect_uri() -> str:
    return get_settings().public_url.rstrip('/') + '/connect'


def _require(device: Device) -> None:
    if device.kind != 'open':
        raise Forbidden('This key belongs to a TRIDENT band')
    if not enabled():
        raise Unavailable('Google Health is not set up on this server')


def describe(device: Device) -> dict:
    if device.kind != 'open':
        raise Forbidden('This key belongs to a TRIDENT band')
    with read_session() as s:
        link = s.get(WearableLink, device.device_id)
        google = {'enabled': enabled(), 'linked': link is not None and not link.error,
                  'synced_to': iso(link.synced_to) if link else None, 'error': link.error if link else None}
    return {'device_id': device.device_id, 'label': device.label, 'server_time_ms': int(time.time() * 1000),
            'google_health': google}


def start(device: Device) -> dict:
    _require(device)
    state = secrets.token_urlsafe(24)
    q = {'client_id': get_settings().google_client_id, 'redirect_uri': _redirect_uri(), 'response_type': 'code',
         'scope': SCOPE, 'access_type': 'offline', 'prompt': 'consent', 'state': state}
    return {'url': f'{AUTH_URL}?{urlencode(q)}', 'state': state}


def _token(c: httpx.Client, **data) -> dict:
    s = get_settings()
    r = c.post(TOKEN_URL, data={'client_id': s.google_client_id, 'client_secret': s.google_client_secret, **data})
    if r.status_code in (400, 401):
        raise PermissionError('Google refused the sign-in')         # expired, revoked or already used
    r.raise_for_status()
    return r.json()


def finish(device: Device, code: str) -> dict:
    _require(device)
    try:
        with _client() as c:
            tok = _token(c, grant_type='authorization_code', code=code, redirect_uri=_redirect_uri())
    except PermissionError:
        raise AppError('Google did not accept this sign-in. Please try again.', status=400, code='google_refused')
    except httpx.HTTPError:
        raise Unavailable('Google could not be reached. Please try again.')
    if not tok.get('refresh_token') or SCOPE not in str(tok.get('scope', '')).split():
        raise AppError('Heart-rate access was not granted. Tick it on the Google page.', status=400,
                       code='google_scope_missing')
    with write_tx() as s:
        link = s.get(WearableLink, device.device_id) or WearableLink(device_id=device.device_id)
        link.provider, link.error, link.synced_to = 'google', None, None
        link.refresh_token = _box().encrypt(tok['refresh_token'].encode()).decode()
        s.add(link)
    try:
        sync(device.device_id)
    except Exception:                                   # the job retries; the link itself is saved
        logger.warning('first Google Health sync failed', exc_info=True)
    with read_session() as s:
        return describe(s.get(Device, device.id))


def unlink(device_id: str) -> None:
    with write_tx() as s:
        link = s.get(WearableLink, device_id)
        if link is None:
            return
        token = link.refresh_token
        s.delete(link)
    try:                                                # withdraw the consent at Google too, best effort
        with _client() as c:
            c.post(REVOKE_URL, data={'token': _box().decrypt(token.encode()).decode()})
    except (httpx.HTTPError, InvalidToken):
        logger.warning('could not revoke a Google Health token')


def _fail(device_id: str, message: str) -> None:
    with write_tx() as s:
        link = s.get(WearableLink, device_id)
        if link is not None:
            link.error = message


def sync(device_id: str) -> int:
    """Import the heart-rate points measured since the last sync; returns how many frames were new."""
    from . import telemetry
    with read_session() as s:
        link = s.get(WearableLink, device_id)
        device = s.scalar(select(Device).where(Device.device_id == device_id))
    if link is None or link.error or device is None or not device.is_active:
        return 0
    now = utcnow()
    since = max(link.synced_to - OVERLAP, now - timedelta(hours=23)) if link.synced_to else now - LOOKBACK
    points, page = [], None
    try:
        with _client() as c:
            token = _token(c, grant_type='refresh_token',
                           refresh_token=_box().decrypt(link.refresh_token.encode()).decode())['access_token']
            for _ in range(20):
                params = {'filter': f'heart_rate.sample_time.physical_time >= "{iso(since)}"', 'pageSize': 10_000}
                if page:
                    params['pageToken'] = page
                r = c.get(POINTS_URL, params=params, headers={'Authorization': f'Bearer {token}'})
                if r.status_code in (401, 403):
                    raise PermissionError('Google refused access')
                r.raise_for_status()
                body = r.json()
                points += body.get('dataPoints') or []
                page = body.get('nextPageToken')
                if not page:
                    break
    except (PermissionError, InvalidToken):
        _fail(device_id, 'Access to the Google account ended. Sign in again.')
        return 0
    samples = []
    for p in points:
        hr = p.get('heartRate') or {}
        t = (hr.get('sampleTime') or {}).get('physicalTime')
        try:
            samples.append({'type': 'heart_rate', 't': t, 'value': float(hr['beatsPerMinute'])})   # int64 as text
        except (KeyError, TypeError, ValueError):
            continue
    samples.sort(key=lambda x: str(x['t']))
    n = 0
    for i in range(0, len(samples), telemetry.MAX_BATCH):          # at most one frame per sample
        n += telemetry.ingest_open(device, {
            'format': 'trident.open/1', 'session_id': 'google-health', 'samples': samples[i:i + telemetry.MAX_BATCH],
            'device': {'vendor': 'Google Health', 'app': 'cloud sync', 'interval_s': INTERVAL_S}}, fuse=False)['accepted']
        with read_session() as s:
            device = s.get(Device, device.id)
    if samples:
        from src.ml.wearable.open_format import time_ms
        newest = max((t for t in (time_ms(x['t']) for x in samples) if t is not None), default=None)
        if newest is not None:
            with write_tx() as s:
                link = s.get(WearableLink, device_id)
                if link is not None:
                    link.synced_to = min(now, telemetry._utc(newest / 1000))
    return n


def sync_all() -> str:
    if not enabled():
        return 'off'
    with read_session() as s:
        ids = list(s.scalars(select(WearableLink.device_id).where(WearableLink.error.is_(None))).all())
    n = failed = 0
    for device_id in ids:
        try:
            n += sync(device_id)
        except Exception:                               # one account must not hold up the others
            failed += 1
            logger.warning('Google Health sync failed for %s', device_id, exc_info=True)
    return f'{len(ids)} accounts, {n} new frames, {failed} failed'
