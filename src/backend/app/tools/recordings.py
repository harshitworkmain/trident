"""Recorded wearable readings of real people, for the simulators and the flood replay.

Pieces of public datasets that no served model was trained on, one entry per 1.5 s step; see
build_recordings.py for where they come from and how they were cut. The people are hospital patients and
study volunteers. None of them was in a flood, and the falls are acted.
"""

from __future__ import annotations

import json
import math
from functools import lru_cache
from typing import Dict, List

from src.ml.wearable.schema import empty_values

from ..config import PROJECT_ROOT

RECORDINGS_DIR = PROJECT_ROOT / 'data' / 'recordings'


@lru_cache(maxsize=1)
def load() -> Dict[str, List[dict]]:
    """Recordings by kind: oximeter, strap, heart_rate, watch (open format), band, band_fall (band frames).
    A missing file only leaves its kinds out: hifd.json is not in git, because HIFD states no licence."""
    out: Dict[str, List[dict]] = {}
    for name in ('public.json', 'hifd.json'):
        path = RECORDINGS_DIR / name
        if not path.exists():
            continue
        d = json.loads(path.read_text(encoding='utf-8'))
        for r in d['recordings']:
            src = d['sources'][r['dataset']]
            r['steps'] = r['steps'] + r['steps'][-1:] * r.get('hold', 0)
            r['source'] = {'title': src['title'], 'url': src['url'], 'people': src['people'], 'subject': r['subject'],
                           'note': r.get('note')}
            out.setdefault(r['kind'], []).append(r)
    return out


def samples(step: dict, t: int, contact: bool = True) -> List[dict]:
    """One step as open-format readings (docs/ANY_WEARABLE.md) taken at time `t` (ms)."""
    out = []
    if 'hr' in step:
        out.append({'type': 'heart_rate', 't': t, 'value': step['hr'], **({'contact': True} if contact else {})})
    if step.get('rr'):
        out.append({'type': 'rr_interval', 't': t, 'values': step['rr']})
    if 'spo2' in step:
        out.append({'type': 'spo2', 't': t, 'value': step['spo2']})
    if 'acc' in step:
        out.append({'type': 'acceleration', 't': t, 'hz': 50, 'placement': 'wrist', 'values': step['acc']})
    return out


def band_values(step: dict) -> Dict[str, float]:
    """One step as the band's schema fields; what the dataset did not record stays NaN."""
    return {**empty_values(), **{k: float(v) for k, v in step['v'].items() if math.isfinite(v)}}
