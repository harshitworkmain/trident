"""Mean wait split into time before a team is assigned, the 5 min set-off and driving (main scenario, 1,000 days).

Usage: python queue_time.py   (reads sim.py and travel.npz beside it)
Uses a copy of sim.py, changed only to record when the final team was assigned; the simulated waits are identical.
"""

import types
from multiprocessing import Pool
from pathlib import Path
import numpy as np

HERE = Path(__file__).parent
s = (HERE / 'sim.py').read_text(encoding='utf-8')
LEAVE = "                arr[j] = clock + tr(loc[k], site[j])\n"
SUMMARY = "        c = v['crit']\n        cw = c & v['wear']\n"
for a, b in (
    (LEAVE, LEAVE + "                taken[j] = int(1000 * (leave[k] - setout - t[j]))\n"),
    ("                taken[j] += 1\n", ""),
    (SUMMARY, "        out[name] = (w, taken / 1000.0, v['crit'])\n        continue\n" + SUMMARY),
):
    assert s.count(a) == 1
    s = s.replace(a, b)
S = types.ModuleType('sim_queue')
S.__file__ = str(HERE / 'sim_queue.py')
exec(compile(s.replace('cache=True', 'cache=False'), S.__file__, 'exec'), S.__dict__)
RULES = {k: S.RULES[k] for k in ('R2', 'R3', 'R13')}
P = dict(S.BASE, teams=13)
CITY = None


def day(seed):
    global CITY
    CITY = CITY or S.City(HERE / 'travel.npz')
    return S.one(P, CITY, seed, RULES)


if __name__ == '__main__':
    with Pool(4) as pool:
        runs = pool.map(day, range(1000, 2000), chunksize=10)
    for r in RULES:
        w = np.concatenate([x[r][0] for x in runs])
        q = np.concatenate([x[r][1] for x in runs])
        print(
            f'{r}: wait {w.mean():.1f} min = before assignment {q.mean():.1f} + set-off {P["setout"]:.1f} + drive {(w - q - P["setout"]).mean():.1f}; assigned within 10 min {100 * (q <= 10).mean():.0f}%'
        )
