"""False alarms on the 55 held-out CAPTURE-24 people, counted the same way for the fall model alone and for the engine.

Usage: python recount_heldout.py <trident repo root> <folder holding _zips/capture24.zip> <out folder>
The engine, model files and frame conversion are the project's own, unchanged. Writes one npz per person:
p = fall probability held at each 1.5 s frame, s72 / s60 = 1 while the fall-and-stillness state is reported.
"""

import sys
import zipfile
from multiprocessing import Pool
from pathlib import Path

sys.path.insert(0, sys.argv[1])
import numpy as np
from src.ml.wearable import paths

paths.RAW_DIR = Path(sys.argv[2])
from src.ml.wearable.data.loaders import load_capture24, capture24_participants
from src.ml.wearable.emulator import emulate
from src.ml.wearable.heads.build import capture24_fall_split
from src.ml.wearable.schema import FRAME_PERIOD_S, FIELD_NAMES
from src.ml.wearable.serving import runtime
from src.ml.wearable.serving.fusion import FusionEngine, load_fusion_config

OUT = Path(sys.argv[3])
M = None


def init():
    global M, C
    M = runtime.load_heads(heads=['fall'])
    C = load_fusion_config()


def job(pid):
    if (OUT / f'{pid}.npz').exists():
        return pid
    f = emulate(next(load_capture24([pid])))
    p = runtime.head_outputs(f, M)['fall']
    vals = f[FIELD_NAMES].to_dict('records')
    res = {}
    for thr in (0.72, 0.60):
        e = FusionEngine(C, {'fall': thr})
        res[f's{int(round(thr * 100))}'] = np.array(
            [e.step(i * FRAME_PERIOD_S, v, [], {'fall': p[i]})['ml_health_state'] for i, v in enumerate(vals)]
        )
    np.savez_compressed(OUT / f'{pid}.npz', p=np.array([np.nan if x is None else float(x) for x in p]), **res)
    return pid


if __name__ == '__main__':
    OUT.mkdir(parents=True, exist_ok=True)
    ids = [p for p in capture24_participants() if capture24_fall_split(p) == 'replay']
    print(len(ids), 'people', flush=True)
    with Pool(4, initializer=init) as pool:
        for i, p in enumerate(pool.imap_unordered(job, ids)):
            print(i + 1, p, flush=True)
