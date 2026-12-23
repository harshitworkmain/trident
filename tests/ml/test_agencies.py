"""Weather agencies' rain as a second opinion: it can add a hazard, never remove one."""

import numpy as np
import pandas as pd
import pytest

from src.ml.weather import agencies

CFG = {'rain_24h_heavy_mm': 64.5, 'rain_24h_very_heavy_mm': 115.6}
TIMES = [t.strftime('%Y-%m-%dT%H:%M:%SZ') for t in pd.date_range('2026-12-01', periods=48, freq='h')]


def rain(*totals):
    x = np.zeros((3, 48))
    x[:, :24] = np.array(totals)[:, None] / 24
    return {'names': ['A', 'B', 'C'], 'rain': x}


@pytest.mark.parametrize('totals,level', [((10, 20, 60), None), ((10, 20, 70), 'watch'), ((70, 80, 10), 'warning'),
                                          ((0, 0, 120), 'warning')])
def test_levels(totals, level):
    out = agencies.hazards(rain(*totals), TIMES, CFG, [])
    assert [h['level'] for h in out] == ([level] if level else [])


def test_only_adds_what_the_model_missed():
    own = [{'type': 'heavy_rain', 'level': 'watch', 'from': TIMES[3], 'to': TIMES[9]}]
    assert agencies.hazards(rain(10, 20, 70), TIMES, CFG, own) == []
    assert agencies.hazards(rain(70, 80, 90), TIMES, CFG, own)[0]['level'] == 'warning'
    assert agencies.hazards(rain(70, 80, 90), TIMES[:12], CFG, []) == []


def test_parse_drops_missing_models_and_past_hours():
    idx = pd.date_range('2026-12-01', periods=96, freq='h')
    h = {'time': [t.strftime('%Y-%m-%dT%H:%M') for t in idx], 'precipitation_ecmwf_ifs025': list(range(96)),
         'precipitation_gfs_seamless': [None] * 96}
    out = agencies.parse({'hourly': h}, pd.Timestamp('2026-12-01T10:30Z'))
    assert out['names'] == ['ECMWF'] and out['rain'].shape == (1, 48) and out['rain'][0, 0] == 11
    with pytest.raises(ValueError):
        agencies.parse({'hourly': {'time': h['time']}}, pd.Timestamp('2026-12-01T10:30Z'))
