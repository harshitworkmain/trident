"""Weather: cached observations + forecast from `src/ml/weather` (refreshed by the scheduler).

The forecast is recomputed every 15 min from live Open-Meteo observations, corrected against the last
weeks of live weather (src/ml/weather/online.py). When the live source fails it falls back to saved data
and retries every 2 min. Requests are served from the cache, so a slow or failing weather API never slows
the dashboard; the payload says which source, when, and whether it is `stale`. Stale data is shown but is
never used as evidence for a decision (hazards, routes).
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta
from typing import Any, Optional

from ..config import get_settings
from ..db import iso, utcnow
from ..errors import Unavailable
from ..realtime import HUB

logger = logging.getLogger('trident.weather')
REFRESH_S = 15 * 60
RETRY_S = 2 * 60           # after a failed live fetch
STALE_H = 3                # observations older than this are not "real time"


class _WeatherCache:
    def __init__(self):
        self.svc: Any = None
        self.error: Optional[str] = None
        self.current: Optional[dict] = None
        self.forecast: Optional[dict] = None
        self.card: Optional[dict] = None
        self.updated_at = None
        self.next_at = 0.0             # time.monotonic() of the next refresh
        self.lock = threading.Lock()

    def _service(self):
        if self.svc is None and self.error is None:
            if not get_settings().weather_enabled:
                self.error = 'weather disabled by configuration'
                return None
            try:
                from src.ml.weather.serving import WeatherService
                self.svc = WeatherService.load()
            except Exception as e:
                self.error = f'{type(e).__name__}: {e}'
                logger.warning('weather model unavailable: %s', self.error)
        return self.svc

    def refresh(self) -> bool:
        with self.lock:
            svc = self._service()
            if svc is None:
                return False
            t0 = time.perf_counter()
            obs = svc.fetch_observations(hours=168)
            self.current = svc.current(obs)
            self.forecast = svc.forecast(obs, hours=48, agencies=self._agencies(svc, obs))
            self.card = self.card or svc.model_card()
            self.updated_at = utcnow()
            logger.info('weather refreshed in %.1fs (source %s, %d hazards)', time.perf_counter() - t0,
                        self.current.get('source'), len(self.forecast.get('hazards', [])))
            self.next_at = time.monotonic() + (REFRESH_S if self.current.get('source') == 'open-meteo' else RETRY_S)
        HUB.publish('weather', {'event': 'updated', 'current': {**self.current, 'stale': self.stale()},
                                'forecast_summary': self.summary()})
        return True

    @staticmethod
    def _agencies(svc, obs):
        """The weather agencies' rain forecast, or None: the model's own forecast must not depend on it."""
        if getattr(obs, 'attrs', {}).get('source') != 'open-meteo':
            return None
        try:
            from src.ml.weather.agencies import fetch
            return fetch(svc.site, obs.index[-1])
        except Exception as e:
            logger.warning('agency rain forecast unavailable: %s: %s', type(e).__name__, e)
            return None

    def refresh_if_due(self) -> str:
        return ('refreshed' if self.refresh() else 'disabled') if time.monotonic() >= self.next_at else 'not due'

    def stale(self) -> bool:
        """True unless the observations are from the last few hours (judged now, not when they were fetched)."""
        seen = (self.current or {}).get('observed_at')
        if not seen:
            return True
        return utcnow() - datetime.fromisoformat(seen.rstrip('Z')) > timedelta(hours=STALE_H)

    def live_hazards(self) -> list:
        """Forecast hazards, or none when the forecast was not issued from current weather."""
        return [] if self.forecast is None or self.stale() else self.forecast.get('hazards', [])

    def _ensure(self):
        if self.forecast is None and not self.refresh():
            raise Unavailable('Weather model is not available', {'reason': self.error})

    def get_current(self) -> dict:
        self._ensure()
        return {**self.current, 'stale': self.stale(), 'cached_at': iso(self.updated_at)}

    def get_forecast(self, hours: int) -> dict:
        self._ensure()
        hours = max(1, min(48, hours))
        return {**self.forecast, 'horizon': self.forecast['horizon'][:hours], 'stale': self.stale(),
                'cached_at': iso(self.updated_at)}

    def get_card(self) -> dict:
        self._ensure()
        return {**self.card, **_card_view(self.card)}

    def summary(self) -> Optional[dict]:
        if self.forecast is None:
            return None
        nxt = self.forecast['horizon'][:24]
        return {'temp_max_24h': max(h['temp_c']['p50'] for h in nxt) if nxt else None,
                'rain_24h_mm': round(sum(h['rain_mm']['p50'] for h in nxt), 1) if nxt else None,
                'hazards': [{'type': h['type'], 'level': h['level']} for h in self.live_hazards()]}

    def status(self) -> dict:
        return {'loaded': self.svc is not None, 'error': self.error, 'updated_at': iso(self.updated_at),
                'stale': self.stale()}


def _card_view(card: dict) -> dict:
    """Flat fields for the console: skill per variable and horizon, the model chosen at 24 h, training range."""
    by_h = (card.get('backtest') or {}).get('by_horizon', {})
    skill = [{'variable': var, 'horizon_h': int(h), 'model_mae': m.get('mae'), 'skill': m.get('skill_vs_persistence'),
              'skill_vs_seasonal_naive': m.get('skill_vs_seasonal_naive'), 'coverage_80': m.get('coverage_80'),
              'persistence_mae': (m['mae'] / (1 - m['skill_vs_persistence'])
                                  if m.get('mae') is not None and m.get('skill_vs_persistence') not in (None, 1) else None)}
             for var, hs in by_h.items() for h, m in hs.items()]
    data = card.get('data') or {}
    return {'model_version': card.get('version'), 'skill': skill,
            'chosen_by_band': card.get('chosen'),
            'chosen': {var: bands.get('13-24', next(iter(bands.values()), None)) for var, bands in
                       (card.get('chosen') or {}).items()},
            'training_data': {'from': data.get('data_start'), 'to': data.get('data_end'), 'rows': data.get('rows'),
                              'source': 'Open-Meteo historical archive (ERA5 to 2016, ECMWF IFS from 2017), hourly'}}


WEATHER = _WeatherCache()
