"""Rain forecasts of the big weather agencies, as a second opinion on heavy rain.

The Trident model only sees one place's past weather, so it cannot know that a cyclone is on its way. The global
models of ECMWF (Europe), NOAA (GFS, USA) and DWD (ICON, Germany) can. Open-Meteo serves all three free, without a key,
for non-commercial use (CC BY 4.0). Nothing here is learned: the numbers are shown next to the model's, can raise a
heavy-rain hazard and make the routes more careful, and never lower either.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import List, Optional

import numpy as np
import pandas as pd

from .data import LIVE_URL

MODELS = {'ecmwf_ifs025': 'ECMWF', 'gfs_seamless': 'NOAA GFS', 'icon_seamless': 'DWD ICON'}
HOURS = 48


def fetch(site: dict, origin: Optional[datetime] = None, timeout: float = 10.0) -> dict:
    """{'names': [...], 'rain': (models, 48) mm per hour for the 48 hours after `origin`}. Raises when unavailable."""
    import httpx
    r = httpx.get(LIVE_URL, params={'latitude': site['lat'], 'longitude': site['lon'], 'hourly': 'precipitation',
                                    'models': ','.join(MODELS), 'forecast_days': 4, 'timezone': 'GMT'}, timeout=timeout)
    r.raise_for_status()
    return parse(r.json(), origin)


def parse(payload: dict, origin: Optional[datetime] = None) -> dict:
    h = payload['hourly']
    idx = pd.to_datetime(h['time']).tz_localize('UTC')
    start = pd.Timestamp(origin or datetime.now(timezone.utc)).floor('h')
    ahead = (idx > start) & (idx <= start + pd.Timedelta(hours=HOURS))
    names, rows = [], []
    for key, name in MODELS.items():
        x = np.array(h.get(f'precipitation_{key}') or [np.nan] * len(idx), dtype=float)[ahead]
        if len(x) == HOURS and np.isfinite(x).mean() >= 0.95:
            names.append(name)
            rows.append(np.clip(np.nan_to_num(x), 0, None))
    if not names:
        raise ValueError('no agency forecast covers the next 48 hours')
    return {'names': names, 'rain': np.array(rows)}


def hazards(agencies: dict, times: List[str], cfg: dict, own: List[dict]) -> List[dict]:
    """Heavy-rain hazards the agencies see and the model does not. Per 24 h: warning when the middle agency expects
    heavy rain or any expects very heavy rain (IMD classes), watch when any expects heavy rain."""
    rank = {'watch': 1, 'warning': 2}
    out = []
    for s in (0, 24):
        if len(times) < s + 24:
            break
        total = agencies['rain'][:, s:s + 24].sum(axis=1)
        level = ('warning' if np.median(total) >= cfg['rain_24h_heavy_mm'] or total.max() >= cfg['rain_24h_very_heavy_mm']
                 else 'watch' if total.max() >= cfg['rain_24h_heavy_mm'] else None)
        first, last = times[s], times[s + 23]
        known = max((rank[h['level']] for h in own if h['type'] == 'heavy_rain' and h['from'] <= last and h['to'] >= first),
                    default=0)
        if level and rank[level] > known:
            out.append({'type': 'heavy_rain', 'level': level, 'from': first, 'to': last, 'source': 'agencies',
                        'reason': 'weather agencies expect ' + ', '.join(
                            f'{n} {t:.0f} mm' for n, t in zip(agencies['names'], total))
                        + f" in these 24 h (IMD heavy >= {cfg['rain_24h_heavy_mm']} mm)"})
    return out


def view(agencies: dict) -> dict:
    r = agencies['rain']
    return {'items': [{'name': n, 'rain_24h_mm': round(float(x[:24].sum()), 1), 'rain_48h_mm': round(float(x.sum()), 1)}
                      for n, x in zip(agencies['names'], r)],
            'attribution': 'ECMWF, NOAA and DWD forecasts via Open-Meteo.com (CC BY 4.0)'}
