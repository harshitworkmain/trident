"""Second review: how many minutes of driving should a held critical alarm be worth, and does the aim change w? Pilot seeds only. Usage: tune_b.py <part 0-3> <out>"""

import sys
from sim import *

part = int(sys.argv[1])
Bn = [0.0, 3.0, 6.0, 10.0, 15.0, 20.0, 30.0, 45.0, 60.0]
Wn = [0.0, 0.1, 0.2, 0.3, 0.5, 0.75, 1.0, 1.5, 2.0, 3.0]
R = (
    {f'b{b}': (2, 4, 0, 0, 0, 0, 0, 0.2, b) for b in Bn}
    | {f'w{w}': (0, 4, 0, 0, 0, 0, 0, w) for w in Wn}
    | {'R14': RULES['R14'], 'R3': RULES['R3']}
)
if __name__ == '__main__':
    out = {t: many(BASE | dict(teams=t), 'travel.npz', 100, R, seed0=5000 + 100 * part, procs=1) for t in (13, 11)}
    np.savez_compressed(f'{sys.argv[2]}/tune{part}.npz', names=list(R), **{f't{k}': v for k, v in out.items()})
