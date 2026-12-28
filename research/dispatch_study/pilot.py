"""Pilot: how busy the teams are under R1 for different team counts (used only to fix the number of teams). pilot.py <teams...>"""

import sys
import time
from sim import *

npz = 'travel.npz'
for m in map(int, sys.argv[1:]):
    t = time.time()
    r = many(dict(BASE, teams=m), npz, 10, {'R1': RULES['R1']}, procs=1)
    print(
        m,
        'busy %.2f' % r[:, 0, 9].mean(),
        'mean wait %.0f' % r[:, 0, 10].mean(),
        'longest %.0f' % r[:, 0, 11].mean(),
        '%.1fs' % (time.time() - t),
        flush=True,
    )
