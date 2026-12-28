"""Second review: does the fall model earn its place? A plain impact threshold feeds the same stillness rule.

Usage: impact_rule.py <trident repo root> <folder with _zips/capture24.zip> <p folder from recount_heldout.py> <out folder>
Saves per frame: s = standard deviation and m = peak of the acceleration size (g), p = fall probability (real path, padded for HIFD).
"""

import sys
from multiprocessing import Pool
from pathlib import Path

sys.path.insert(0, sys.argv[1])
import numpy as np
from src.ml.wearable import paths

paths.RAW_DIR = Path(sys.argv[2])
from src.ml.wearable.data.loaders import load_capture24, capture24_participants, load_hifd
from src.ml.wearable.emulator import emulate
from src.ml.wearable.heads.build import capture24_fall_split
from src.ml.wearable.serving import runtime
from src.ml.wearable.serving.replay import _stasis_case

PD, OUT = Path(sys.argv[3]), Path(sys.argv[4])


def job(pid):
    if (OUT / f'{pid}.npz').exists():
        return pid
    f = emulate(next(load_capture24([pid])))
    p = np.load(PD / f'{pid}.npz', allow_pickle=True)
    assert len(p['p']) == len(f)
    np.savez_compressed(
        OUT / f'{pid}.npz',
        s=f.imu_acc_std_g.to_numpy(),
        m=f.imu_acc_max_g.to_numpy(),
        p=p['p'],
        s72=p['s72'],
        s60=p['s60'],
    )
    return pid


if __name__ == '__main__':
    OUT.mkdir(parents=True, exist_ok=True)
    if sys.argv[-1] == 'hifd':
        paths.RAW_DIR = Path(sys.argv[2])
        M = runtime.load_heads(heads=['fall'])
        R = []
        for r in load_hifd():
            f = emulate(r)
            y = bool(f.m_is_fall.iloc[0]) if 'm_is_fall' in f else bool(r.meta['is_fall'])
            n = len(f)
            f = _stasis_case(f)
            p = runtime.head_outputs(f, M)['fall']
            R.append(
                (
                    y,
                    n,
                    f.imu_acc_std_g.to_numpy(),
                    f.imu_acc_max_g.to_numpy(),
                    np.array([np.nan if x is None else float(x) for x in p]),
                )
            )
        np.save(OUT / 'hifd.npy', np.array(R, dtype=object), allow_pickle=True)
        print(len(R), sum(r[0] for r in R))
        sys.exit()
    ids = [p for p in capture24_participants() if capture24_fall_split(p) == 'replay']
    with Pool(4) as pool:
        for i, p in enumerate(pool.imap_unordered(job, ids)):
            print(i + 1, p, flush=True)
