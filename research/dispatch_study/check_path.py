"""Same victims through the simulator and through an exact event-by-event queue (no clock ticks). Usage: check_path.py <servers>"""

import sys
import heapq
import numpy as np
from sim import BASE, RULES, City, one, victims

c = int(sys.argv[1])
C = City('travel.npz')
for tick in (0.25, 0.05):
    p = dict(
        BASE,
        per_h=0.8 * c,
        hours=1500,
        teams=c,
        crit=0.0,
        wear=0.0,
        setout=0.0,
        scene=60.0,
        handover=0.0,
        shape=1.0,
        zero=True,
        tick=tick,
    )
    d, e = [], []
    for s in range(12):
        v = victims(p, np.random.default_rng(s))
        f = [0.0] * c
        w = []
        for t, x in zip(v['t'], v['scene']):
            b = max(t, heapq.heappop(f))
            w.append(b - t)
            heapq.heappush(f, b + x)
        d.append(one(p, C, s, {'R1': RULES['R1']})['R1'][10] - np.mean(w))
        e.append(np.mean(w))
    print(
        f'{c} servers, step {tick} min: exact path mean {np.mean(e):.2f}, simulator minus exact {np.mean(d):.2f} (range {min(d):.2f} to {max(d):.2f})'
    )
