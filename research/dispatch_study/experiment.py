"""Full comparison. Usage: experiment.py <part 0-3> <out dir>; the four parts split every scenario's seeds evenly."""

import sys
import json
import time
from sim import *

part, out = int(sys.argv[1]), Path(sys.argv[2])
out.mkdir(exist_ok=True)
B = BASE | dict(teams=13)
OAT = {'main': {}}


def add(k, vals):
    for v in vals:
        OAT[f'{k}={v}'] = {k: v}


add('teams', [11, 12, 15, 18, 25])
add('per_h', [10.0, 15.0])
add('wear', [0.1, 0.6, 1.0])
add('crit', [0.05, 0.25])
add('fa_mult', [0.0, 0.5, 2.0, 5.0, 10.0])
add('catch_other', [0.5, 0.9])
add('roads', ['dry', 'severe'])
add('sites', ['spread'])
add('scene', [15.0, 30.0])
add('setout', [2.0, 10.0, 20.0])
add('inj_crit', [0.3, 0.9])
add('crit_now', [0.0, 1.0])
add('onset_mean', [30.0, 120.0])
add('button', [0.2])
add('severe_false', [0.5])
add('fall_s', [60.0, 600.0])
OAT['fall setting 0.6 (tuned)'] = dict(catch_fall=0.846, fa_8h=1.197)
OAT['falls only'] = dict(mix=(1.0, 0.0, 0.0))
OAT['others only'] = dict(mix=(0.0, 0.5, 0.5))
add('lag', [5.0, 15.0])
OAT['step 3 s'] = dict(tick=0.05)
LONG = {'main', 'falls only', 'others only', 'fall setting 0.6 (tuned)'}  # 1,000 runs
JOINT = {
    f'fa{f}_w{w}_t{m}': dict(fa_mult=f, wear=w, teams=m)
    for f in (0.0, 1.0, 5.0, 10.0)
    for w in (0.1, 0.3, 0.6, 1.0)
    for m in (12, 13, 15)
}
JR = {k: RULES[k] for k in ('R2', 'R3', 'R5', 'R6', 'R8', 'R9', 'R11', 'R13', 'R14')}
AB = {
    'full rule': RULES['R8'],
    'no score limit': (2, 2, 2, 0, 0.85, 60, 4),
    'no risk limit': (2, 2, 2, 80, 0, 60, 4),
    'no 60 s': (2, 2, 2, 80, 0.85, 0, 4),
    'any lower-priority donor': (2, 2, 2, 80, 0.85, 60, 0),
    'no score, any donor': (2, 2, 2, 0, 0.85, 60, 0),
    'score 60, any donor': (2, 2, 2, 60, 0.85, 60, 0),
    'relaxed rule': RULES['R9'],
    'any alarm': RULES['R6'],
}
todo = (
    [('oat', 'main', {}, 1000, RULES), ('ablation', 'main', {}, 1000, AB)]
    + [('oat', k, v, 1000 if k in LONG else 400, RULES) for k, v in OAT.items() if k != 'main']
    + [('joint', k, v, 200, JR) for k, v in JOINT.items()]
)
res = {}
t0 = time.time()
for g, k, ch, n, rules in todo:
    q = n // 4
    res[f'{g}|{k}'] = many(B | ch, 'travel.npz', q, rules, seed0=1000 + part * q, procs=1)
    print(part, g, k, round(time.time() - t0, 1), flush=True)
    if k == 'main':
        np.savez_compressed(out / f'part{part}.npz', **res)
np.savez_compressed(out / f'part{part}.npz', **res)
print('done', part, round(time.time() - t0, 1), flush=True)
