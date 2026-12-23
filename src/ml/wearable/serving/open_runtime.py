"""Serving runtime for devices other than the TRIDENT band (frames from `open_format.to_frames`).

Same models, windows and fusion rules as the band, with one difference: a check runs only while the
device sends what that check needs. The band can always be assessed, so its quiet state is STABLE. Here
the quiet state says how much was looked at:

    LIMITED        at least one check is running and none has fired
    NOT_ASSESSED   readings arrive, but no check can run on them (a heart rate alone, for example)
"""

from __future__ import annotations

import math
from collections import deque
from typing import Dict, List, Sequence

import numpy as np

from ..schema import FIELD_NAMES, FRAME_PERIOD_S, empty_values
from .runtime import DeviceRuntime, HeadModel, head_available

NOT_ASSESSED, LIMITED = 'NOT_ASSESSED', 'LIMITED'
QUIET_STATES = (NOT_ASSESSED, LIMITED)
MAX_GAP_FRAMES = 4                     # 6 s; after a longer gap the model windows start again
_COL = {name: i for i, name in enumerate(FIELD_NAMES)}


def _share(block: np.ndarray, field: str) -> float:
    return float(np.isfinite(block[:, _COL[field]]).mean())


def open_head_available(head: str, block: np.ndarray, rr: Sequence[Sequence[float]]) -> bool:
    """Stricter than the band's gate: every kind of input the head was trained on, for most of the window."""
    if head == 'stress':
        return False                   # needs the band's calibrated EDA sensor and baseline
    if head in ('fall', 'activity'):
        return _share(block, 'imu_acc_max_g') >= 0.75
    beats = sum(1 for r in rr if len(r)) / max(1, len(rr))
    if head == 'hr_trust':
        return beats >= 0.5 and _share(block, 'ppg_bpm') >= 0.5 and _share(block, 'imu_acc_std_g') >= 0.75
    return head_available(head, block, rr)


class OpenRuntime(DeviceRuntime):
    available = staticmethod(open_head_available)

    def __init__(self, models: Dict[str, HeadModel]):
        super().__init__(models)
        self.fusion.open_source = True
        self._seq = None
        self._contact, self._contact_seq = math.nan, None
        self._recent = {'temp_skin_c': deque(maxlen=10), 'water_wet': deque(maxlen=10)}      # last 15 s

    def step_frame(self, seq: int, values: Dict[str, float], rr_ms: Sequence[float], meta: dict) -> dict:
        missing = 0 if self._seq is None else seq - self._seq - 1
        if missing > MAX_GAP_FRAMES:
            self.engine.clear_window()
            self.fusion.break_in_data()
            self.last = {h: None for h in self.last}
            for seen in self._recent.values():
                seen.clear()
        else:                          # the models expect one frame every 1.5 s: keep the time axis true
            for q in range(seq - missing, seq):
                self._step(q, {**empty_values(), 'ppg_finger_on': self._contact}, [])
        self._seq = seq
        if math.isfinite(values['ppg_finger_on']):
            self._contact, self._contact_seq = values['ppg_finger_on'], seq
        elif self._contact_seq is not None and seq - self._contact_seq <= MAX_GAP_FRAMES + 1:
            values = {**values, 'ppg_finger_on': self._contact}        # e.g. a frame with only a position
        if meta.get('contact_reported'):
            self.fusion.contact_reported = True
        out = self._step(seq, values, rr_ms)
        out['checks'] = self.checks(seq * FRAME_PERIOD_S)
        if out['ml_health_state'] == 'STABLE':
            out.update(ml_health_state=LIMITED if out['checks'] else NOT_ASSESSED, ml_risk_score=0.0)
        return out

    def _step(self, seq: int, values: Dict[str, float], rr_ms: Sequence[float]) -> dict:
        for field, seen in self._recent.items():
            seen.append(math.isfinite(values[field]))
        return self.step(seq * FRAME_PERIOD_S, values, rr_ms)

    def _steady(self, field: str) -> bool:
        seen = self._recent[field]
        return len(seen) == seen.maxlen and sum(seen) >= 0.75 * len(seen)

    def checks(self, t: float) -> List[str]:
        """The states that could be raised from what the device is sending right now."""
        f, has = self.fusion, {h: v is not None for h, v in self.last.items()}
        motion, trusted_hr = has.get('fall', False), has.get('hr_trust', False)
        out = []
        no_pulse_rule = motion and f.contact_reported and f.contact_since is not None
        if no_pulse_rule or (trusted_hr and has.get('rhythm')):
            out.append('CARDIAC_ARREST')
        spo2 = f.spo2.window(t, 15)
        if len(spo2) >= 3 and t - spo2[-1][0] < 5:
            out.append('ASPIRATION_HYPOXIA')
        if motion:
            out.append('CONCUSSIVE_STASIS')
        if motion and trusted_hr and f.bpm_baseline is not None:
            out.append('CRUSH_ENTRAPMENT')
        cooling = f.temp.slope(t, f.cfg['hypothermia']['temp_slope_window_s']) is not None
        if cooling and self._steady('temp_skin_c') and (trusted_hr or self._steady('water_wet')):
            out.append('HYPOTHERMIA_RISK')
        return out
