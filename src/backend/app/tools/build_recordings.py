"""Cut short pieces of public recordings for the simulators and the flood replay (data/recordings/*.json).

    python -m src.backend.app.tools.build_recordings

The app only reads the result; this needs the downloads listed in `SOURCES` under
data/raw/wearable_ml_datasets. No served model was trained on any of them. They are not equally untouched:
the alarm thresholds of the fusion rules were chosen with HIFD and Stress-Predict (config/fusion.yaml).

People are taken in the order the datasets list them, not by how the models react, except that the oximeter
list puts the four patients with the lowest oxygen between four others. HIFD states no licence, so its
pieces go to a separate file that git ignores.
"""

from __future__ import annotations

import json
import math
from typing import Dict, List

import numpy as np

from src.ml.wearable import paths
from src.ml.wearable.data.loaders import load_hifd, load_mimic_perform_af, load_stress_predict
from src.ml.wearable.emulator import detect_beats, emulate, firmware_bpm
from src.ml.wearable.schema import FIELD_NAMES, FRAME_PERIOD_S

from .recordings import RECORDINGS_DIR

SOURCES = {
    'bidmc': {'title': 'BIDMC PPG and Respiration Dataset', 'people': 'intensive-care patients',
              'url': 'https://physionet.org/content/bidmc/1.0.0/', 'licence': 'ODC-BY 1.0'},
    'mimic_perform_af': {'title': 'MIMIC PERform AF Dataset', 'people': 'intensive-care patients',
                         'url': 'https://zenodo.org/records/6807403', 'licence': 'ODbL 1.0'},
    'stress_predict': {'title': 'Stress-Predict Dataset', 'people': 'volunteers in a stress study',
                       'url': 'https://github.com/italha-d/Stress-Predict-Dataset', 'licence': 'MIT'},
    'hifd': {'title': 'HIFD fall dataset', 'people': 'volunteers acting falls',
             'url': 'https://github.com/nhoyh/HR_IMU_falldetection_dataset', 'licence': 'none stated'},
}
OXIMETER = ['32', '01', '49', '02', '22', '03', '46', '04']     # low oxygen, ordinary, low oxygen, ...
PER_GROUP = 3                       # rhythm: this many patients with atrial fibrillation and without
FALLERS, BAND_FALLERS = 8, 2
STEPS = 400                         # 10 minutes
LYING_STEPS = 60                    # 90 s: how long the still end of a fall recording is held
IMU_ROWS = 75                       # one 1.5 s step at 50 Hz


def _round(x: float, n: int = 3) -> float:
    return round(float(x), n)


def _beat_steps(beats_s: np.ndarray, n: int) -> List[dict]:
    """Heart rate and beat intervals per step, computed from the recorded beats as the band does."""
    rr, ends, bpm = firmware_bpm(np.asarray(beats_s, dtype=float))
    steps: List[dict] = [{} for _ in range(n)]
    for r, t, b in zip(rr, ends, bpm):
        k = int(t // FRAME_PERIOD_S)
        if k < n:
            steps[k].setdefault('rr', []).append(round(r))
            steps[k]['hr'] = _round(b, 1)
    return steps


def oximeters() -> List[dict]:
    import pandas as pd
    out = []
    for n in OXIMETER:
        d = pd.read_csv(paths.RAW_DIR / 'bidmc_numerics' / f'bidmc_{n}_Numerics.csv', skipinitialspace=True)
        steps = []
        for i in range(int(len(d) // FRAME_PERIOD_S)):
            row = d.iloc[int(i * FRAME_PERIOD_S)]
            steps.append({k: float(row[c]) for k, c in (('hr', 'HR'), ('spo2', 'SpO2')) if math.isfinite(row[c])})
        out.append({'kind': 'oximeter', 'dataset': 'bidmc', 'subject': n, 'steps': steps})
    return out


def straps() -> List[dict]:
    groups: Dict[int, List[dict]] = {1: [], 0: []}
    for r in load_mimic_perform_af():
        if len(groups[r.meta['af']]) < PER_GROUP:
            groups[r.meta['af']].append({'kind': 'strap', 'dataset': r.dataset, 'subject': r.subject.split('_')[-1],
                                         'note': 'atrial fibrillation' if r.meta['af'] else 'regular rhythm',
                                         'steps': _beat_steps(detect_beats(r.bvp), STEPS)})
    return [x for pair in zip(groups[1], groups[0]) for x in pair]


def _band_steps(frames) -> List[dict]:
    return [{'v': {k: _round(row[k], 4) for k in FIELD_NAMES if math.isfinite(row[k])}, 'rr': [round(x) for x in row['rr_ms']]}
            for _, row in frames.iterrows()]


def stress_study() -> List[dict]:
    """The first three volunteers as wearers of the band (every signal), the next three as heart rate only."""
    out = []
    for i, r in enumerate(load_stress_predict()):
        if i >= 6:
            break
        frames = emulate(r).iloc[:2 * STEPS]
        if i < 3:
            out.append({'kind': 'band', 'dataset': r.dataset, 'subject': r.subject, 'steps': _band_steps(frames)})
        else:
            out.append({'kind': 'heart_rate', 'dataset': r.dataset, 'subject': r.subject,
                        'steps': [{'hr': _round(b, 1)} if math.isfinite(b) else {} for b in frames['ppg_bpm']]})
    return out


def falls() -> List[dict]:
    """Per volunteer: the recorded daily activities one after another, then a recorded fall. The recording ends
    a few seconds after the fall, so its last still 1.5 s is held (`hold`) to stand for lying still."""
    people: Dict[str, dict] = {}
    for r in load_hifd():
        people.setdefault(r.subject, {})[r.meta['scenario']] = r
    out = []
    for subject, trials in list(people.items())[:FALLERS]:
        fall = next((trials[k] for k in ('fall3', 'fall1', 'fall2') if k in trials), None)
        if fall is None:
            continue
        chosen = [trials[k] for k in ('write', 'walk', 'eat', 'wash') if k in trials] + [fall]
        steps, band = [], []
        for r in chosen:
            n = len(r.acc.data) // IMU_ROWS
            part = _beat_steps(r.beats_s, n)
            for i, s in enumerate(part):
                s['acc'] = [[_round(x) for x in row] for row in r.acc.data[i * IMU_ROWS:(i + 1) * IMU_ROWS]]
            steps += part
            band += _band_steps(emulate(r))
        peak = [max(math.dist((0, 0, 0), row) for row in s['acc']) for s in steps]
        first = len(steps) - len(fall.acc.data) // IMU_ROWS
        rec = {'dataset': 'hifd', 'subject': subject.split('_')[1], 'hold': LYING_STEPS,
               'event': first + int(np.argmax(peak[first:]))}
        out.append({'kind': 'watch', **rec, 'steps': steps})
        if len([x for x in out if x['kind'] == 'band_fall']) < BAND_FALLERS:
            out.append({'kind': 'band_fall', **rec, 'steps': band})
    return out


def _write(name: str, recs: List[dict]) -> None:
    used = {r['dataset'] for r in recs}
    path = RECORDINGS_DIR / name
    path.write_text(json.dumps({'sources': {k: v for k, v in SOURCES.items() if k in used}, 'recordings': recs},
                               separators=(',', ':')), encoding='utf-8')
    print(path, f'{path.stat().st_size / 1e6:.1f} MB', [(r['kind'], r['subject'], len(r['steps'])) for r in recs])


def main() -> None:
    RECORDINGS_DIR.mkdir(parents=True, exist_ok=True)
    _write('public.json', oximeters() + straps() + stress_study())
    _write('hifd.json', falls())


if __name__ == '__main__':
    main()
