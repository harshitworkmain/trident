"""Third review: size of the surge against number of teams. Usage: surge.py <part 0-3> <out dir>"""

import sys
from sim import *

part = int(sys.argv[1])
R = {k: RULES[k] for k in ('R3', 'R5', 'R13', 'R14', 'R16', 'R17')}
if __name__ == '__main__':
    r = {
        f'{lab}|{t}': many(BASE | dict(teams=t, peak=q), 'travel.npz', 100, R, seed0=1000 + 100 * part, procs=1)
        for lab, q in (('1.5', 1 / 6), ('2', 1 / 3), ('2.5', 0.5))
        for t in (13, 15, 18)
    }
    np.savez_compressed(f'{sys.argv[2]}/surge{part}.npz', names=list(R), **r)
