"""Simulator against the exact Erlang C mean wait (M/M/c, first come first served, no travel). Usage: check_queue.py <servers>"""

import sys
import math
import numpy as np
from sim import BASE, RULES, City, one

c = int(sys.argv[1])
mean = 60.0
lam = 0.8 * c  # per hour, 80% busy
p = dict(
    BASE,
    per_h=lam,
    hours=1500,
    teams=c,
    crit=0.0,
    wear=0.0,
    setout=0.0,
    scene=mean,
    handover=0.0,
    shape=1.0,
    zero=True,
    tick=0.25,
)
a = lam * mean / 60
s = sum(a**k / math.factorial(k) for k in range(c))
q = a**c / math.factorial(c) / (1 - a / c)
exact = q / (s + q) * mean / (c - a)
w = np.array([one(p, City('travel.npz'), i, {'R1': RULES['R1']})['R1'][10] for i in range(20)])
print(
    f'servers {c}: exact {exact:.2f} min, simulated {w.mean():.2f} +- {1.96*w.std(ddof=1)/20**.5:.2f} (time step adds up to ~0.6)'
)
