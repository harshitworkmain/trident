"""Main scenario with the errors of the 6 g impact detector. Usage: impact_sim.py <part 0-3> <out dir>"""

import sys
from sim import *

part = int(sys.argv[1])
R = {k: RULES[k] for k in ('R3', 'R4', 'R5', 'R13', 'R14', 'R16', 'R17')}
CH = dict(teams=13, catch_fall=84 / 104, fa_8h=0.7012, severe_true=1.0, severe_false=1.0)
if __name__ == '__main__':
    np.savez_compressed(
        f'{sys.argv[2]}/impact{part}.npz',
        names=list(R),
        main=many(BASE | CH, 'travel.npz', 250, R, seed0=1000 + 250 * part, procs=1),
        falls=many(BASE | CH | dict(mix=(1.0, 0.0, 0.0)), 'travel.npz', 250, R, seed0=1000 + 250 * part, procs=1),
    )
