"""Second review: what could a perfect wearable add to the combined rule? Usage: ceiling.py <part 0-3> <out dir>"""

import sys
from sim import *

part = int(sys.argv[1])
S = {'13 teams': dict(teams=13), '11 teams': dict(teams=11), 'peaked': dict(teams=13, peak=1 / 3)}
if __name__ == '__main__':
    r = {}
    for k, ch in S.items():
        for w in (0.3, 1.0):
            for lab, s0 in (('pilot', 5000), ('main', 1000)):
                r[f'{k}|{w}|{lab}'] = many(
                    BASE | ch | dict(wear=w), 'travel.npz', 100, CEILING, seed0=s0 + 100 * part, procs=1
                )
                print(part, k, w, lab, flush=True)
    np.savez_compressed(f'{sys.argv[2]}/ceiling{part}.npz', names=list(CEILING), **r)
