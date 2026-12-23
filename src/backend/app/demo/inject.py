"""Injected signals: replace chosen band readings of a recording before they are sent.

This is fault injection. It shows that a rule reacts to the signal it was written for; it says nothing about how
often the rule would be right on real patients.

A number moves from its present value to the target over `ramp_s` of the wearer's time, as a body would; a switch
acts at once. Beats are injected as intervals, and the heart rate is computed from them as the band does, so the
rhythm and heart-rate-trust models judge the injected beats like any others.
"""

from __future__ import annotations

import math
import random
from collections import deque
from typing import Dict, List, Optional, Tuple

from src.ml.wearable.schema import FRAME_PERIOD_S

# name: (lowest, highest, value to start from when the recording has none, label, unit)
NUMBERS = {
    'hr': (25, 215, 75.0, 'Heart rate', 'bpm'),
    'spo2': (60, 100, 97.0, 'Blood oxygen', '%'),
    'skin_c': (20, 42, 34.0, 'Skin temperature', '°C'),
    'eda_ratio': (0.5, 5, 1.0, 'Sweat level vs. own normal', '×'),
    'depth_m': (0, 10, 0.0, 'Depth under water', 'm'),
    'battery_v': (3.0, 4.2, 4.0, 'Band battery', 'V'),
}
SWITCHES = {
    'no_beats': 'No heartbeat',
    'irregular': 'Irregular heartbeat',
    'still': 'Lying still',
    'moving': 'Moving about',
    'wet': 'In water',
    'contact_off': 'Band off the skin',
    'sensors_off': 'All body sensors dead',
}
PRESETS = {
    'cardiac_arrest': ('Heart stops', {'no_beats': True, 'still': True}, 10),
    'fast_rhythm': ('Very fast, irregular heartbeat', {'hr': 205, 'irregular': True, 'still': True}, 30),
    'low_oxygen': ('Oxygen falls', {'spo2': 84}, 60),
    'drowning': ('Under water, oxygen falls', {'spo2': 82, 'wet': True, 'depth_m': 3}, 60),
    'blood_loss': ('Blood-loss shock', {'hr': 155, 'skin_c': 30, 'eda_ratio': 2, 'still': True}, 300),
    'trapped': ('Trapped: still, heart racing', {'hr': 125, 'still': True}, 30),
    'hypothermia': ('Cold water', {'skin_c': 28, 'wet': True}, 300),
    'stress': ('Panic', {'hr': 118, 'eda_ratio': 3}, 60),
    'band_off': ('Band taken off while moving', {'contact_off': True, 'moving': True}, 10),
    'low_battery': ('No heartbeat, but the battery is low', {'no_beats': True, 'still': True, 'battery_v': 3.2}, 1),
}
HPA_PER_M = 98.1                       # fresh water
AIR_HPA = 1010.0


def check(signals: Dict[str, object]) -> Dict[str, object]:
    """Validated copy, or ValueError with a message for the operator."""
    out: Dict[str, object] = {}
    for k, v in signals.items():
        if k in SWITCHES:
            if not isinstance(v, bool):
                raise ValueError(f'{SWITCHES[k]} is either on or off')
            if v:
                out[k] = True
        elif k in NUMBERS:
            if v is None:
                continue
            lo, hi, *_ = NUMBERS[k]
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
                raise ValueError(f'{NUMBERS[k][3]} must be between {lo:g} and {hi:g}')
            out[k] = float(v)
        else:
            raise ValueError(f'Unknown signal {k!r}')
    if out.get('still') and out.get('moving'):
        raise ValueError('Choose either lying still or moving about')
    return out


class Injector:
    """Applies the chosen signals to one wearer's frames, in order."""

    def __init__(self, seed: int = 0):
        self.rng = random.Random(seed)
        self.signals: Dict[str, object] = {}
        self.ramp_s = 60.0
        self.since: Optional[float] = None                 # wearer's time when the present signals were set
        self.start: Dict[str, float] = {}
        self.now: Dict[str, float] = {}                    # last value sent, so a new target continues from it
        self.beat_in_s = 0.0
        self.last_rr: deque = deque(maxlen=4)

    def set(self, signals: Dict[str, object], ramp_s: float = 60.0) -> None:
        self.signals, self.ramp_s, self.since = check(signals), max(0.0, float(ramp_s)), None

    def _number(self, name: str, t: float, recorded: Optional[float]) -> float:
        have = recorded if recorded is not None and math.isfinite(recorded) else NUMBERS[name][2]
        start = self.start.setdefault(name, self.now.get(name, have))
        share = 1.0 if self.ramp_s <= 0 else min(1.0, (t - self.since) / self.ramp_s)
        self.now[name] = start + (float(self.signals[name]) - start) * share
        return self.now[name]

    def _beats(self, bpm: float, spread: float) -> List[float]:
        """Beat intervals that end within this frame."""
        rr, left = [], FRAME_PERIOD_S
        while self.beat_in_s <= left:
            left -= self.beat_in_s
            gap = min(2000.0, max(271.0, 60_000 / bpm * (1 + self.rng.gauss(0, spread))))
            rr.append(round(gap))
            self.beat_in_s = gap / 1000
        self.beat_in_s -= left
        return rr

    def apply(self, t: float, values: Dict[str, float], rr: List[float]) -> Tuple[Dict[str, float], List[float]]:
        s = self.signals
        if not s:
            self.now.clear()
            return values, rr
        if self.since is None:
            self.since, self.start = t, {}
            self.now = {k: x for k, x in self.now.items() if k in s}
        v, rr, r = dict(values), list(rr), self.rng
        if s.get('still'):
            v.update(imu_acc_max_g=0.995 + r.random() * 0.004, imu_acc_min_g=0.985, imu_acc_mean_g=0.99,
                     imu_acc_std_g=0.002 + r.random() * 0.001, imu_gyro_max_dps=1.4, imu_gyro_mean_dps=1.0)
        if s.get('moving'):
            v.update(imu_acc_max_g=1.4 + r.random() * 0.5, imu_acc_min_g=0.5 + r.random() * 0.2, imu_acc_mean_g=1.03,
                     imu_acc_std_g=0.2 + r.random() * 0.1, imu_gyro_max_dps=180 + r.random() * 80, imu_gyro_mean_dps=70.0)
        if 'hr' in s or s.get('irregular'):
            recorded = v['ppg_bpm'] if math.isfinite(v['ppg_bpm']) else self.now.get('hr', NUMBERS['hr'][2])
            bpm = self._number('hr', t, recorded) if 'hr' in s else recorded
            rr = self._beats(bpm, 0.22 if s.get('irregular') else 0.015)
            self.last_rr.extend(rr)
            v['ppg_finger_on'] = 1.0
            if self.last_rr:
                v['ppg_bpm'] = 60_000 / (sum(self.last_rr) / len(self.last_rr))
        if s.get('no_beats'):
            rr = []
            v.update(ppg_bpm=math.nan, ppg_finger_on=1.0)
        if 'spo2' in s:
            v.update(ppg_spo2=self._number('spo2', t, v['ppg_spo2']), ppg_spo2_valid=1.0)
        if 'skin_c' in s:
            v['temp_skin_c'] = self._number('skin_c', t, v['temp_skin_c'])
        if 'eda_ratio' in s:
            base = v['eda_baseline_us'] if math.isfinite(v['eda_baseline_us']) and v['eda_baseline_us'] > 0 else 0.5
            was = v['eda_us'] / base if math.isfinite(v['eda_us']) else None
            v.update(eda_baseline_us=base, eda_us=base * self._number('eda_ratio', t, was))
        if s.get('wet'):
            v['water_wet'] = 1.0
        if 'depth_m' in s:
            v['baro_hpa'] = AIR_HPA + HPA_PER_M * self._number('depth_m', t, None)
        if 'battery_v' in s:
            v['power_batt_v'] = self._number('battery_v', t, v['power_batt_v'])
        if s.get('contact_off'):
            rr = []
            v.update(ppg_finger_on=0.0, ppg_bpm=math.nan, ppg_spo2=math.nan, ppg_spo2_valid=0.0)
        if s.get('sensors_off'):
            rr = []
            v.update({k: math.nan for k in v if k.split('_')[0] in ('imu', 'ppg', 'eda', 'temp', 'baro', 'water')})
        return v, rr
