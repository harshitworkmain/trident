"""How long does Trident's fall alarm last, and how often is it "severe"? (HIFD, the project's own engine, unchanged)

Usage: python alarm_persistence.py <trident repo root> <out.json>
Each recorded trial is followed by its last frame repeated (lying still), as in the project's replay, for 60 s
(reproduces the published figure) and for 900 s (shows when the alarm ends while the person is still motionless).
Only the fall model runs; the fall alarm needs no other model.
"""

import json
import sys
from pathlib import Path
import numpy as np
import pandas as pd

sys.path.insert(0, sys.argv[1])
from src.ml.wearable.data.loaders import load_hifd
from src.ml.wearable.emulator import emulate
from src.ml.wearable.schema import FRAME_PERIOD_S, FIELD_NAMES
from src.ml.wearable.serving import runtime
from src.ml.wearable.serving.fusion import FusionEngine, load_fusion_config

models = runtime.load_heads(heads=['fall'])
cfg = load_fusion_config()
rows = []
for rec in load_hifd():
    f = emulate(rec)
    if not len(f):
        continue
    n = len(f)
    pad = f.iloc[[-1] * int(900 / FRAME_PERIOD_S)]
    g = pd.concat([f, pad], ignore_index=True)
    p = runtime.head_outputs(g, models)['fall']
    vals = g[FIELD_NAMES].to_dict('records')
    impact = int(np.argmax(f['imu_acc_max_g'].to_numpy()))
    for thr in (0.6, 0.72):
        eng = FusionEngine(cfg, {'fall': thr})
        outs = [eng.step(i * FRAME_PERIOD_S, v, list(g['rr_ms'].iloc[i]), {'fall': p[i]}) for i, v in enumerate(vals)]
        on = [i for i, o in enumerate(outs) if o['ml_health_state'] == 'CONCUSSIVE_STASIS']
        within60 = [i for i in on if i < n + int(60 / FRAME_PERIOD_S)]
        rows.append(
            {
                'subject': rec.subject,
                'trial': rec.trial,
                'fall': bool(rec.meta['is_fall']),
                'thr': thr,
                'alarm60': bool(within60),
                'alarm': bool(on),
                'peak_g': float(f['imu_acc_max_g'].max()),
                'latency_s': (on[0] - impact) * FRAME_PERIOD_S if on else None,
                'on_s': len(on) * FRAME_PERIOD_S if on else None,
                'end_after_impact_s': (on[-1] + 1 - impact) * FRAME_PERIOD_S if on else None,
                'risk': max(outs[i]['ml_risk_score'] for i in on) if on else None,
                'last_state': outs[-1]['ml_health_state'],
            }
        )
d = pd.DataFrame(rows)
out = {}
for (thr, fall), g in d.groupby(['thr', 'fall']):
    a = g[g.alarm60]
    out[f'thr{thr}_{"fall" if fall else "adl"}'] = {
        'trials': len(g),
        'alarm_within_60s_pad': int(g.alarm60.sum()),
        'share': round(g.alarm60.mean(), 4),
        'severe_share_of_alarms': round(float((a.risk >= 0.85).mean()), 4),
        'latency_median_s': float(a.latency_s.median()),
        'alarm_duration_s_median_min_max': [float(a.on_s.median()), float(a.on_s.min()), float(a.on_s.max())],
        'alarm_end_after_impact_s_median': float(a.end_after_impact_s.median()),
        'state_after_15min_still': a.last_state.value_counts().to_dict(),
    }
json.dump(out, open(sys.argv[2], 'w'), indent=1)
d.to_csv(Path(sys.argv[2]).with_suffix('.csv'), index=False)
print(json.dumps(out, indent=1))
