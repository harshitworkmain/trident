"""Open sample format (`trident.open/1`): readings from any wearable, mapped onto schema-2 frames.

The band sends finished 1.5 s frames. Other devices report single readings at their own pace, so a
client sends timestamped samples and this module groups them into the same 1.5 s frames:

    {"format": "trident.open/1", "session_id": "a1b2", "device": {"vendor": "WHOOP", "interval_s": 1},
     "samples": [{"type": "heart_rate", "t": 1797960000000, "value": 72}, ...]}

A signal the device did not send stays NaN. Nothing is estimated or filled in here.
Contract, units and device notes: docs/ANY_WEARABLE.md.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from .schema import FIELDS, FRAME_PERIOD_S, IMU_HZ, RR_MAX_MS, RR_MIN_MS, Frame, empty_values

FORMAT = 'trident.open/1'
STEP_MS = int(FRAME_PERIOD_S * 1000)
MAX_SAMPLES = 5000
MAX_FRAMES = 200
MAX_AGE_MS = 24 * 3600 * 1000          # older readings are refused
MAX_AHEAD_MS = 60 * 1000               # a clock further ahead would block later readings
MIN_HZ, MAX_HZ = 30, 200               # the wrist datasets behind the fall and activity models start at 32 Hz
G_MS2 = 9.80665

_RANGE = {f.name: (f.lo, f.hi) for f in FIELDS}
# type -> (frame field, {accepted unit: conversion}); the first unit is the default
SCALARS = {
    'heart_rate': ('ppg_bpm', {'bpm': lambda x: x}),
    'spo2': ('ppg_spo2', {'%': lambda x: x}),
    'skin_temperature': ('temp_skin_c', {'degC': lambda x: x, 'degF': lambda x: (x - 32) / 1.8}),
    'eda': ('eda_us', {'uS': lambda x: x}),
    'pressure': ('baro_hpa', {'hPa': lambda x: x, 'Pa': lambda x: x / 100}),
}
TYPES = (*SCALARS, 'rr_interval', 'acceleration', 'water_contact', 'location', 'battery')


class FormatError(ValueError):
    """The request as a whole cannot be read (a single bad sample is skipped and counted instead)."""


def _number(x: Any) -> Optional[float]:
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return None
    try:
        v = float(x)
    except OverflowError:
        return None
    return v if math.isfinite(v) else None


def time_ms(t: Any) -> Optional[float]:
    """Epoch milliseconds, or ISO 8601 with a time zone."""
    if isinstance(t, str):
        try:
            dt = datetime.fromisoformat(t.replace('Z', '+00:00'))
        except ValueError:
            return None
        return None if dt.tzinfo is None else dt.astimezone(timezone.utc).timestamp() * 1000
    return _number(t)


def _acceleration(s: dict, t: float, bins: Dict[int, List[np.ndarray]]) -> Optional[str]:
    """Adds one chunk to the per-frame sample lists; returns the reason when it is not usable."""
    if s.get('placement') != 'wrist':
        return 'acceleration_not_on_wrist'       # the fall and activity models only know wrist movement
    hz, unit, rows = _number(s.get('hz')), s.get('unit', 'g'), s.get('values')
    if hz is None or not MIN_HZ <= hz <= MAX_HZ:
        return 'acceleration_rate'
    if unit not in ('g', 'm/s2') or not isinstance(rows, list) or not 1 <= len(rows) <= MAX_HZ * 60:
        return 'bad_value'
    try:
        xyz = np.asarray(rows, dtype=np.float64)
    except (TypeError, ValueError, OverflowError):
        return 'bad_value'
    if xyz.ndim != 2 or xyz.shape[1] != 3 or not np.isfinite(xyz).all():
        return 'bad_value'
    if unit == 'm/s2':
        xyz = xyz / G_MS2
    k = max(1, round(hz / IMU_HZ))
    if k > 1:                                    # average down to about the band's rate, so peaks compare
        n = len(xyz) // k * k
        if n == 0:
            return 'bad_value'
        xyz = xyz[:n].reshape(-1, k, 3).mean(axis=1)
    rate = hz / k
    steps = ((t + np.arange(len(xyz)) * 1000.0 / rate) // STEP_MS).astype(np.int64)
    for q in np.unique(steps):
        bins[int(q)].append((rate, xyz[steps == q]))
    return None


def _imu_values(chunks) -> Optional[Dict[str, float]]:
    rate = chunks[0][0]
    xyz = np.concatenate([c for _, c in chunks])
    if len(xyz) < 0.8 * rate * FRAME_PERIOD_S:   # a partly covered frame would look calmer than it was
        return None
    mag = np.linalg.norm(xyz, axis=1)
    lo, hi = _RANGE['imu_acc_max_g']
    if not lo <= mag.max() <= hi:
        return None
    mean = xyz.mean(axis=0)
    norm = float(np.linalg.norm(mean))
    return {'imu_acc_max_g': float(mag.max()), 'imu_acc_min_g': float(mag.min()), 'imu_acc_mean_g': float(mag.mean()),
            'imu_acc_std_g': float(mag.std()), 'imu_n': float(len(mag)),
            'imu_tilt_deg': math.degrees(math.acos(max(-1.0, min(1.0, mean[2] / norm)))) if norm > 0 else math.nan}


def to_frames(body: Any, now_ms: float) -> Tuple[List[Frame], dict]:
    """(frames in time order, report). `seq` is the frame's 1.5 s step since the epoch, so sending the same
    readings twice gives the same frames, and storage drops the repeats."""
    if not isinstance(body, dict) or body.get('format') != FORMAT:
        raise FormatError(f'format must be "{FORMAT}"')
    samples = body.get('samples', [])
    if not isinstance(samples, list):
        raise FormatError('samples must be a list')
    if len(samples) > MAX_SAMPLES:
        raise FormatError(f'At most {MAX_SAMPLES} samples per request')
    ignored: Counter = Counter()
    values: Dict[int, Dict[str, float]] = defaultdict(empty_values)
    rr: Dict[int, List[float]] = defaultdict(list)
    meta: Dict[int, dict] = defaultdict(dict)
    acc: Dict[int, list] = defaultdict(list)
    timed = []
    for s in samples:
        t = time_ms(s.get('t')) if isinstance(s, dict) else None
        if t is None:
            ignored['bad_time'] += 1
        elif t > now_ms + MAX_AHEAD_MS:
            ignored['in_the_future'] += 1
        elif t < now_ms - MAX_AGE_MS:
            ignored['too_old'] += 1
        else:
            timed.append((t, s))
    timed.sort(key=lambda x: x[0])
    used = 0
    for t, s in timed:
        kind, q = s.get('type'), int(t // STEP_MS)
        why = None
        if not isinstance(kind, str) or kind not in TYPES:
            why = 'unknown_type'
        elif kind == 'acceleration':
            why = _acceleration(s, t, acc)
        elif kind == 'rr_interval':
            raw = s.get('values') if isinstance(s.get('values'), list) else [s.get('value')]
            good = [x for x in map(_number, raw[:200]) if x is not None and RR_MIN_MS <= x <= RR_MAX_MS]
            rr[q] += good
            why = None if good else 'out_of_range'
        elif kind == 'location':
            lat, lng = _number(s.get('lat')), _number(s.get('lng'))
            if lat is None or lng is None or abs(lat) > 90 or abs(lng) > 180:
                why = 'out_of_range'
            else:
                values[q].update(gps_lat=lat, gps_lng=lng)
                a = _number(s.get('accuracy_m'))
                if a is not None and a >= 0:
                    meta[q]['accuracy_m'] = round(a, 1)
        elif kind == 'battery':
            p = _number(s.get('value'))
            if p is None or not 0 <= p <= 100:
                why = 'out_of_range'
            else:
                meta[q]['battery_pct'] = round(p)
        elif kind == 'water_contact':
            if not isinstance(s.get('value'), bool):
                why = 'bad_value'
            else:
                values[q]['water_wet'] = float(s['value'])
        else:
            field, units = SCALARS[kind]
            unit = s.get('unit', next(iter(units)))
            x = _number(s.get('value'))
            lo, hi = _RANGE[field]
            if kind == 'heart_rate' and isinstance(s.get('contact'), bool):
                values[q]['ppg_finger_on'] = float(s['contact'])       # the device itself says so
                meta[q]['contact_reported'] = True
            if not isinstance(unit, str) or unit not in units:
                why = 'unknown_unit'
            elif x is None:
                why = 'bad_value'
            elif not lo <= units[unit](x) <= hi:
                why = 'out_of_range'                                   # includes 0 bpm, "no pulse found"
            else:
                values[q][field] = units[unit](x)
                if field == 'ppg_spo2':
                    values[q]['ppg_spo2_valid'] = 1.0
        if why:
            ignored[why] += 1
        else:
            used += 1
    for q, chunks in acc.items():
        imu = _imu_values(chunks)
        if imu is None:
            ignored['acceleration_incomplete_frame'] += 1
        else:
            values[q].update(imu)
    steps = sorted({*values, *rr, *meta})
    if len(steps) > MAX_FRAMES:
        raise FormatError(f'At most {MAX_FRAMES} steps of {FRAME_PERIOD_S} s per request')
    frames = []
    for q in steps:
        v = values[q]
        if math.isnan(v['ppg_finger_on']) and (math.isfinite(v['ppg_bpm']) or rr[q]):
            v['ppg_finger_on'] = 1.0             # a pulse reading implies the sensor is on the skin
        frames.append(Frame(device_id='', schema=2, values=v, rr_ms=list(rr[q]), seq=q, meta=dict(meta[q])))
    return frames, {'samples': len(samples), 'used': used, 'ignored': dict(ignored)}
