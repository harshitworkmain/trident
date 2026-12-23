"""Download the records behind the flood replay (data/floods/<year>.json). Needs internet; the app never runs this.

    python -m src.backend.app.tools.fetch_floods

Hourly weather: Open-Meteo archive (ERA5 up to 2016, ECMWF IFS from 2017). Daily river discharge: Open-Meteo Flood API (GloFAS
reanalysis). Both are free, keyless and CC BY 4.0. Each file starts 40 days before the event, because the
forecast needs 8 days of history and the live calibration another 30, and ends 3 days after it, so the
forecast can be compared with what happened.
"""

from __future__ import annotations

import json
from datetime import date, timedelta

import httpx

from src.ml.weather.config import load_config
from src.ml.weather.data import COLUMNS, fetch_archive

from ..services.public_data import FLOOD_API, RIVERS
from ..services.replay import DATA_DIR, EVENTS

DIGITS = {'rh': 0, 'cloud': 0}


def main() -> None:
    site = load_config()['site']
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    for e in EVENTS:
        start = (date.fromisoformat(e['start']) - timedelta(days=40)).isoformat()
        end = (date.fromisoformat(e['end']) + timedelta(days=3)).isoformat()
        wx = fetch_archive(site, start, end)
        r = httpx.get(FLOOD_API, timeout=60, params={
            'latitude': ','.join(str(x[1]) for x in RIVERS), 'longitude': ','.join(str(x[2]) for x in RIVERS),
            'daily': 'river_discharge', 'start_date': start, 'end_date': end})
        r.raise_for_status()
        out = {'weather': {'start': wx.index[0].strftime('%Y-%m-%dT%H:%M:%SZ'), 'source': 'Open-Meteo archive (ERA5 to 2016, ECMWF IFS from 2017)',
                           **{c: [None if x != x else round(float(x), DIGITS.get(c, 1)) for x in wx[c]] for c in COLUMNS}},
               'rivers': [{'name': name, 'date': d['daily']['time'], 'discharge_m3s': d['daily']['river_discharge']}
                          for (name, _, _), d in zip(RIVERS, r.json())]}
        path = DATA_DIR / f"{e['id']}.json"
        path.write_text(json.dumps(out, separators=(',', ':')), encoding='utf-8')
        print(path, f'{path.stat().st_size / 1024:.0f} KB,', len(wx), 'hours')


if __name__ == '__main__':
    main()
