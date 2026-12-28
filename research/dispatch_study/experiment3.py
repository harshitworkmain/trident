"""Runs added in the second review. Usage: experiment3.py <part 0-3> <out dir>"""

import sys
import time
from sim import *

part, out = int(sys.argv[1]), Path(sys.argv[2])
out.mkdir(exist_ok=True)
B = BASE | dict(teams=13)
TODO = {
    'main': ({}, 1000),
    'peaked demand': (dict(peak=1 / 3), 400),
    'planned with dry-road times': (dict(plan='dry'), 400),
    'trip estimates off': (dict(noise=0.5), 400),
    'twice the size': (dict(per_h=25.0, teams=26), 400),
}
if __name__ == '__main__':
    res = {}
    t0 = time.time()
    for k, (ch, n) in TODO.items():
        q = n // 4
        res[f'oat|{k}'] = many(B | ch, 'travel.npz', q, RULES, seed0=1000 + part * q, procs=1)
        print(part, k, round(time.time() - t0), flush=True)
        np.savez_compressed(out / f'part{part}.npz', **res)
