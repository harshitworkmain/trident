"""The simulator's score and priority against Trident's own triage.py on 20,000 random callers. Usage: check_score.py <repo root>"""

import sys
import importlib.util
import numpy as np

spec = importlib.util.spec_from_file_location('triage', sys.argv[1] + '/src/backend/app/services/triage.py')
T = importlib.util.module_from_spec(spec)
spec.loader.exec_module(T)
r = np.random.default_rng(1)
bad = 0
sup = ['none', 'critical', 'limited', 'adequate']
for _ in range(20000):
    inj, ppl, f, btn = r.random() < 0.5, 1 + r.poisson(2), r.random() < 0.5, r.random() < 0.3
    vul = {k: bool(r.random() < 0.3) for k in ('medical', 'pregnant', 'elderly', 'children', 'disabled')}
    w, fd = r.integers(0, 4, 2)
    old = r.random() < 0.3
    wait = r.random() * 90
    pr, sc, _ = T.score(
        dict(
            emergency_type='flood',
            people_injured=int(inj),
            people_to_rescue=ppl,
            vulnerabilities=vul,
            water_availability=sup[w],
            food_availability=sup[fd],
            age=75 if old else 40,
            source='wearable' if btn else 'web',
        ),
        dict(alert_level='critical' if f else 'info', online=True),
        wait,
    )
    pts = (
        15
        + 10 * inj
        + min(10, 2 * (ppl - 1))
        + sum(p for k, p in zip(('medical', 'pregnant', 'elderly', 'children', 'disabled'), (12, 8, 6, 6, 8)) if vul[k])
    )
    pts += [10, 7, 2, 0][w] + [10, 7, 2, 0][fd] // 2 + 4 * old
    x = min(100, pts + 40 * btn + 30 * f + (min(20, 2 * int(wait // 5)) if wait >= 5 else 0))
    bad += (x != sc) or (5 - (x >= 15) - (x >= 30) - (x >= 45) - (x >= 60) != pr)
print('score mismatches out of 20000:', bad)
