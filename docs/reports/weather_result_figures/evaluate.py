"""Score the served weather model on weather it was never trained on, with and without the live correction.

The production models were fitted on data up to 24 Oct 2026. This script downloads what followed (free, no key),
re-issues the forecasts Trident would have made every 3 hours and scores them. It also scores the heavy-rain rule that
uses the weather agencies' own archived forecasts. No model is trained. Writes `results.json`, which `make_figures.py` draws.

    python docs/reports/weather_result_figures/evaluate.py             # uses saved downloads in data/raw/weather/check
    python docs/reports/weather_result_figures/evaluate.py --refresh   # downloads them again

Weather data by Open-Meteo.com (CC BY 4.0, free for non-commercial use): ERA5 / ECMWF archive, historical forecast archive
(the live API's own product) and the previous-runs archive.
"""
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[2]
sys.path.insert(0, str(ROOT))
from src.ml.weather import agencies, metrics, online  # noqa: E402
from src.ml.weather.baselines import _point  # noqa: E402
from src.ml.weather.config import TARGETS  # noqa: E402
from src.ml.weather.data import _om_frame, _om_get, clean  # noqa: E402
from src.ml.weather.predict import finalize  # noqa: E402
from src.ml.weather.serving import WeatherService  # noqa: E402

RAW = ROOT / 'data/raw/weather/check'
FIRST, LAST = '2026-09-01', '2026-12-21'                     # live-check download; the first weeks are only history
RAIN_FROM = '2024-01-20'                                      # the previous-runs archive starts in January 2024
START = pd.Timestamp('2026-10-25', tz='UTC')                 # first hour after the training data
URLS = {'archive': 'https://archive-api.open-meteo.com/v1/archive',
        'live': 'https://historical-forecast-api.open-meteo.com/v1/forecast',
        'runs': 'https://previous-runs-api.open-meteo.com/v1/forecast'}
H, RAIN24 = 48, 64.5
B = 1000


def get(name, start, end, refresh, model=None):
    path = RAW / f"{name}{'_' + model if model else ''}_{start}_{end}.csv"
    if path.exists() and not refresh:
        df = pd.read_csv(path, index_col='time', parse_dates=['time'])
        return df if name == 'runs' else clean(df)            # clean() also rounds to float32, as in serving
    q = {'latitude': 13.0827, 'longitude': 80.2707, 'start_date': start, 'end_date': end}
    if name == 'runs':
        import httpx
        r = httpx.get(URLS[name], timeout=60, params={**q, 'timezone': 'GMT', 'models': ','.join(agencies.MODELS),
                                                      'hourly': 'precipitation_previous_day1,precipitation_previous_day2'})
        r.raise_for_status()
        h = r.json()['hourly']
        df = pd.DataFrame({k: np.array(v, float) for k, v in h.items() if k != 'time'},
                          index=pd.to_datetime(h['time']).tz_localize('UTC'))
        df.index.name = 'time'
    else:
        df = clean(_om_frame(_om_get(URLS[name], {**q, **({'models': model} if model else {})})))
    RAW.mkdir(parents=True, exist_ok=True)
    df.to_csv(path)
    return df


def block_ci(a, b, days, seed=42):
    """95% CI of the relative change in mean error (b vs a), resampling 5-day blocks of origins."""
    blocks = days // 5
    ids = np.unique(blocks)
    sa = np.array([np.nansum(a[blocks == i]) for i in ids])
    sb = np.array([np.nansum(b[blocks == i]) for i in ids])
    pick = np.random.default_rng(seed).integers(0, len(ids), (B, len(ids)))
    return np.percentile(sb[pick].sum(1) / sa[pick].sum(1) - 1, [2.5, 97.5]).round(4).tolist()


def live_check(df):
    """Forecasts from every third hour after START, before and after the live correction."""
    svc = WeatherService.load()
    cfg, prep, n = svc.online_cfg, svc.predictor.prepare(df), len(df)
    first = int(svc.spec['min_history_h']) - 1
    allpos = np.arange(first, n)
    served, _ = svc._served(prep, allpos)                    # exactly the code that serves the console
    pos = np.arange(df.index.get_loc(START), n - H, 3)
    fut = pos[:, None] + np.arange(1, H + 1)[None]
    truth = {v: prep.values[v][fut].astype(float) for v in TARGETS}
    before = {v: served[v][pos - first] for v in TARGETS}
    after = {v: before[v].copy() for v in TARGETS}
    for i, p in enumerate(pos):
        past = online.origins(p + 1, svc.spec['min_history_h'], cfg)
        off = online.fit_all({v: served[v][past - first] for v in cfg['variables']}, prep.values, past, p, cfg)
        for v, o in off.items():
            after[v][i] = finalize(v, before[v][i] + o)
    for i in (0, len(pos) // 2, len(pos) - 1):               # the shortcut above must equal the served forecast
        p = pos[i]
        n_req = online.history_hours(cfg, int(svc.spec['min_history_h']), H)
        one = svc.forecast_arrays(df.iloc[max(0, p + 1 - n_req):p + 1])[1]
        for v in TARGETS:
            assert np.allclose(one[v], after[v][i], atol=1e-3), (v, i, np.abs(one[v] - after[v][i]).max())
    days = (df.index[pos] - START).days.to_numpy()
    out = {'origins': len(pos), 'first_origin': str(df.index[pos[0]]), 'last_origin': str(df.index[pos[-1]]), 'variables': {}}
    for v in TARGETS:
        r = {}
        for name, p in (('before', before[v]), ('after', after[v])):
            r[name] = {k: x.round(5).tolist() for k, x in metrics.per_horizon(p, truth[v]).items()}
        for ref in ('persistence', 'seasonal_naive'):
            r[f'mae_{ref}'] = np.nanmean(np.abs(_point(ref, prep.values[v], pos, H) - truth[v]), axis=0).round(5).tolist()
        ea, eb = (np.abs(x[v][:, :, 1] - truth[v]).mean(1) for x in (before, after))
        r['mae_change'], r['mae_change_ci'] = float(eb.sum() / ea.sum() - 1), block_ci(ea, eb, days)
        r['daily_mae'] = {k: [round(float(e[days == d].mean()), 4) for d in np.unique(days)] for k, e in (('before', ea), ('after', eb))}
        out['variables'][v] = r
    i24 = 23                                                  # the 24 h ahead forecast through time, for one plot
    out['trace'] = {'time': [str(t) for t in df.index[pos + 24]],
                    **{v: {'obs': truth[v][:, i24].round(2).tolist(), 'before': before[v][:, i24].round(2).tolist(),
                           'after': after[v][:, i24].round(2).tolist()} for v in ('temp', 'rh', 'wind')}}
    return out


def score(f, o):
    ok = ~np.isnan(o)
    hits, fa, miss = int((f & (o >= RAIN24))[ok].sum()), int((f & (o < RAIN24))[ok].sum()), int((~f & (o >= RAIN24))[ok].sum())
    return {'observed': hits + miss, 'forecast': hits + fa, 'hits': hits, 'hit_rate': hits / (hits + miss) if hits + miss else None,
            'far': fa / (hits + fa) if hits + fa else None, 'csi': hits / (hits + miss + fa) if hits + miss + fa else None}


def episodes(mask, stride=3):
    """Separate wet spells: event origins closer than 48 h belong to the same storm."""
    i = np.flatnonzero(mask)
    return int(len(i) > 0) + int((np.diff(i) * stride > 48).sum())


def agency_check(era, runs, origins):
    """Agency rain for the 24 h after each origin. `previous_day1` is the value forecast about a day before each hour,
    `previous_day2` two days before, so nothing issued after the origin is used."""
    rain, out = era['rain'], {}
    pos = era.index.get_indexer(origins)
    cum = np.concatenate([[0], np.nancumsum(rain.to_numpy(float))])
    for d, a in ((1, 0), (2, 24)):
        obs = cum[pos + a + 25] - cum[pos + a + 1]
        tot = {}
        for m, name in agencies.MODELS.items():
            x = runs[f'precipitation_previous_day{d}_{m}'].reindex(era.index)
            s = x.rolling(24, min_periods=23).sum().to_numpy()
            tot[name] = s[pos + a + 24]
        t = np.array(list(tot.values()))
        have = np.isfinite(t).sum(0) == 3
        o = np.where(have, obs, np.nan)
        with np.errstate(invalid='ignore'):
            r = {n: score(x >= RAIN24, o) for n, x in tot.items()}
            r['Rule: watch or warning'] = score(np.nanmax(np.where(have, t, 0), 0) >= RAIN24, o)
            r['Rule: warning'] = score((np.median(np.nan_to_num(t), 0) >= RAIN24) | (np.nanmax(np.where(have, t, 0), 0) >= 115.6), o)
        out[f'next_{a + 1}-{a + 24}h'] = {'origins': int(have.sum()), 'storms': episodes((o >= RAIN24)), 'scores': r,
                                          'all_observed': int((obs >= RAIN24).sum())}
    return out


def main():
    refresh = '--refresh' in sys.argv
    svc = WeatherService.load()
    inputs = {'live': get('live', FIRST, LAST, refresh), 'gfs': get('live', FIRST, LAST, refresh, 'gfs_seamless'),
              'era5': get('archive', FIRST, LAST, refresh, 'era5').loc[:'2026-12-15 23:00']}   # last days are preliminary
    archive = get('archive', RAIN_FROM, LAST, refresh)       # the product the model was trained on
    runs = get('runs', RAIN_FROM, LAST, refresh)
    saved = svc.live_cache                                    # what the running service really received
    res = {'mean_difference': {}}
    if saved.exists():
        got = pd.read_csv(saved, index_col='time', parse_dates=['time']).iloc[:-30]
        res['mean_difference'] = {k: (got - d).dropna(how='all').abs().mean().round(3).to_dict() for k, d in {**inputs, 'archive': archive}.items()}
        print('service input vs each archive, mean |difference|:', json.dumps(res['mean_difference']))
    with ProcessPoolExecutor(3) as ex:
        res.update(zip(inputs, ex.map(live_check, inputs.values())))
    stored = json.loads((ROOT / 'models/weather/1.0.0/metrics.json').read_text())
    n = stored['split']['n_test_origins']
    end = pd.Timestamp('2026-10-24 23:00', tz='UTC') - pd.Timedelta(hours=H)
    res['stored_split'] = stored['split']
    o = pd.date_range(end=end, periods=n, freq='3h')         # the stored backtest's own origins
    res['agencies_test_year'] = agency_check(archive, runs, o)
    want = {k: v['p90']['observed_events'] for k, v in stored['rain_events_test']['acc24'].items()}
    assert want == {k: v['all_observed'] for k, v in res['agencies_test_year'].items()}, 'heavy-rain events differ from the stored backtest'
    o = pd.date_range(pd.Timestamp('2024-01-25', tz='UTC'), archive.index[-1] - pd.Timedelta(hours=H), freq='3h')
    res['agencies_since_2024'] = agency_check(archive, runs, o)
    (OUT / 'results.json').write_text(json.dumps(res, separators=(',', ':')), encoding='utf-8')
    for k in inputs:
        r = res[k]
        print(k, r['origins'], r['first_origin'], r['last_origin'])
        for v, x in r['variables'].items():
            f = lambda m, s: np.mean(x[s][m])
            print(f"  {v:5} MAE {f('mae','before'):.3f} -> {f('mae','after'):.3f} ({x['mae_change']:+.1%} {x['mae_change_ci']}) pinball "
                  f"{f('pinball','before'):.4f} -> {f('pinball','after'):.4f} cover {f('coverage_80','before'):.2f} -> {f('coverage_80','after'):.2f}"
                  f" naive {np.mean(x['mae_seasonal_naive']):.3f}")
    for k in ('agencies_test_year', 'agencies_since_2024'):
        print(k, json.dumps(res[k]))


if __name__ == '__main__':
    main()
