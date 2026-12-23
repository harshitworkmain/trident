"""Live calibration: correct the trained forecaster against the most recent observed weather.

The models carry fixed offsets (`calibration.json`) from a 2025 calibration slice. The weather regime drifts, and
Open-Meteo may feed another product than the one in the training archive, so those offsets go stale. With today's
live input (the training product itself) the gain is small: docs/WEATHER_MODEL.md section 7. At every refresh this module

1. re-issues the forecasts the model would have made over the last `window_days`, from the observations
   already in the live request (nothing has to be stored between runs),
2. compares them with what then happened, using only targets at or before the current hour,
3. shifts each quantile by the matching quantile of those recent errors, shrunk towards zero when
   there is little evidence.

The network weights and boosters are never changed. Only temperature, humidity and wind are corrected:
on Dec 2025 - Oct 2026 data the same correction made rain and pressure slightly worse (docs/WEATHER_MODEL.md
section 7), and after a dry spell it could pull the upper rain quantile down just before the next storm.
"""

from __future__ import annotations

from typing import Dict, Optional

import numpy as np

from .calibration import QS

DEFAULTS = {'enabled': True, 'window_days': 28, 'origin_stride_h': 3, 'half_life_days': 10.0,
            'shrink_days': 3.0, 'smooth_h': 5, 'min_days': 5, 'variables': ['temp', 'rh', 'wind']}


def settings(cfg: Optional[dict]) -> dict:
    return {**DEFAULTS, **((cfg or {}).get('online_calibration') or {})}


def history_hours(cfg: dict, min_history_h: int, horizon: int) -> int:
    """Observations to request so that the whole window can be re-forecast."""
    return min_history_h + int(cfg['window_days'] * 24) + horizon if cfg['enabled'] else min_history_h


def origins(n_rows: int, min_history_h: int, cfg: dict) -> np.ndarray:
    """Past origins to re-forecast, aligned to the newest, each with a full feature history."""
    last = n_rows - 1
    first = max(min_history_h - 1, last - int(cfg['window_days'] * 24))
    return np.arange(last - 1, first - 1, -int(cfg['origin_stride_h']))[::-1]


def weighted_quantile(x: np.ndarray, w: np.ndarray, q: float) -> float:
    order = np.argsort(x)
    x, w = x[order], w[order]
    c = np.cumsum(w) - 0.5 * w
    return float(np.interp(q * w.sum(), c, x))


def fit(pred: np.ndarray, truth: np.ndarray, age_h: np.ndarray, cfg: dict) -> np.ndarray:
    """pred (n, H, 3), truth (n, H) with NaN where the target is still in the future, age_h (n, H) hours
    since each target -> offsets (H, 3)."""
    H = pred.shape[1]
    out = np.zeros((H, 3))
    lam = np.log(2) / (cfg['half_life_days'] * 24)
    for h in range(H):
        resid = truth[:, h, None] - pred[:, h, :]
        ok = np.isfinite(resid).all(axis=1)
        if not ok.any():
            continue
        w = np.exp(-lam * age_h[ok, h])
        # Errors a few hours apart are nearly the same error, so evidence is counted in days, not rows.
        days = w.sum() * cfg['origin_stride_h'] / 24
        if ok.sum() * cfg['origin_stride_h'] / 24 < cfg['min_days']:
            continue
        shrink = days / (days + cfg['shrink_days'])
        out[h] = [shrink * weighted_quantile(resid[ok, k], w, QS[k]) for k in range(3)]
    s = int(cfg['smooth_h'])
    if s > 1 and H >= s:
        pad = np.pad(out, ((s // 2, s // 2), (0, 0)), mode='edge')
        out = np.stack([np.convolve(pad[:, k], np.ones(s) / s, mode='valid') for k in range(3)], axis=1)
    return out


def fit_all(preds: Dict[str, np.ndarray], values: Dict[str, np.ndarray], pos: np.ndarray, now: int,
            cfg: dict) -> Dict[str, np.ndarray]:
    """Offsets per variable. `preds` are the served (statically calibrated) forecasts from `pos`;
    targets after position `now` are never read."""
    H = next(iter(preds.values())).shape[1]
    fut = pos[:, None] + np.arange(1, H + 1)[None, :]
    known = fut <= now
    age = (now - fut).astype(float)
    out = {}
    for v in cfg['variables']:
        truth = np.where(known, values[v][np.minimum(fut, now)].astype(np.float64), np.nan)
        out[v] = fit(preds[v], truth, age, cfg)
    return out
