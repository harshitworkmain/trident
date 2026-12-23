"""Readings from any wearable -> schema-2 frames, and what may be concluded from them."""

import math

import numpy as np
import pytest

from src.ml.wearable import paths
from src.ml.wearable.open_format import FORMAT, MAX_FRAMES, FormatError, to_frames
from src.ml.wearable.serving.open_runtime import LIMITED, NOT_ASSESSED, OpenRuntime

T0 = 1_797_960_000_000                 # a multiple of 1.5 s
NOW = T0 + 3_600_000


def frames(*samples, now=NOW):
    return to_frames({'format': FORMAT, 'samples': list(samples)}, now)


def hr(t, v=72, **kw):
    return {'type': 'heart_rate', 't': t, 'value': v, **kw}


def test_samples_are_grouped_into_steps_and_resending_gives_the_same_frames():
    s = [hr(T0 + 1600, 80), hr(T0 + 100, 70), hr(T0 + 1400, 71), {'type': 'rr_interval', 't': T0 + 5, 'values': [800, 810]}]
    f, report = frames(*s)
    assert [x.seq for x in f] == [T0 // 1500, T0 // 1500 + 1]
    assert f[0].values['ppg_bpm'] == 71 and f[0].rr_ms == [800, 810] and f[1].values['ppg_bpm'] == 80
    assert report == {'samples': 4, 'used': 4, 'ignored': {}}
    again, _ = frames(*s)
    assert [(x.seq, x.values['ppg_bpm']) for x in again] == [(x.seq, x.values['ppg_bpm']) for x in f]


def test_a_missing_signal_stays_missing():
    v = frames(hr(T0))[0][0].values
    assert v['ppg_finger_on'] == 1
    assert all(math.isnan(v[k]) for k in ('ppg_spo2', 'temp_skin_c', 'eda_us', 'imu_acc_std_g', 'gps_lat'))


def test_units_and_time_formats():
    f, _ = frames({'type': 'skin_temperature', 't': '2026-12-22T23:30:00+05:30', 'value': 95, 'unit': 'degF'},
                  {'type': 'pressure', 't': '2026-12-22T18:00:00Z', 'value': 101_300, 'unit': 'Pa'},
                  now=1_797_962_400_000 + 60_000)
    assert len(f) == 1
    assert f[0].values['temp_skin_c'] == pytest.approx(35) and f[0].values['baro_hpa'] == pytest.approx(1013)


def test_bad_samples_are_counted_not_fatal():
    f, report = frames(hr(T0), hr(T0, 0), hr(T0, 'x'), hr(None), hr(NOW + 120_000), hr(NOW - 90_000_000), 'junk',
                       hr('2026-12-22T18:00:00'), {'type': 'steps', 't': T0, 'value': 3}, hr(T0, unit='Hz'),
                       {'type': 'location', 't': T0, 'lat': 200, 'lng': 1})
    assert len(f) == 1 and report['used'] == 1
    assert report['ignored'] == {'out_of_range': 2, 'bad_value': 1, 'bad_time': 3, 'in_the_future': 1, 'too_old': 1,
                                 'unknown_type': 1, 'unknown_unit': 1}


def test_requests_that_cannot_be_read():
    for body in ({}, [], {'format': 'x'}, {'format': FORMAT, 'samples': {}}):
        with pytest.raises(FormatError):
            to_frames(body, NOW)
    with pytest.raises(FormatError):
        frames(*[hr(T0 + 1500 * i) for i in range(MAX_FRAMES + 1)])


def test_only_wrist_movement_counts():
    g = [[0, 0, 1.0]] * 75
    f, report = frames({'type': 'acceleration', 't': T0, 'hz': 50, 'placement': 'pocket', 'values': g})
    assert f == [] and report['ignored'] == {'acceleration_not_on_wrist': 1}
    f, _ = frames({'type': 'acceleration', 't': T0, 'hz': 50, 'placement': 'wrist', 'values': g})
    assert f[0].values['imu_acc_mean_g'] == 1 and f[0].values['imu_n'] == 75
    f, _ = frames({'type': 'acceleration', 't': T0, 'hz': 100, 'unit': 'm/s2', 'placement': 'wrist',
                   'values': [[0, 0, 9.80665]] * 150})
    assert f[0].values['imu_acc_mean_g'] == pytest.approx(1) and f[0].values['imu_n'] == 75
    f, report = frames({'type': 'acceleration', 't': T0, 'hz': 50, 'placement': 'wrist', 'values': g[:30]})
    assert f == [] and report['ignored'] == {'acceleration_incomplete_frame': 1}


# ─── what is concluded ───────────────────────────────────────────────────────

@pytest.fixture(scope='module')
def models():
    if not (paths.MODELS_DIR / 'registry.json').exists():
        pytest.skip('models not installed')
    from src.ml.wearable.serving.runtime import load_heads
    return load_heads()


def run(models, n, make, start=0, rt=None):
    rt = rt or OpenRuntime(models)
    outs = []
    for i in range(start, start + n):
        f, _ = to_frames({'format': FORMAT, 'samples': make(i, T0 + 1500 * i)}, T0 + 10 ** 7)
        outs += [rt.step_frame(x.seq, x.values, x.rr_ms, x.meta) for x in f]
    return rt, outs


def wrist(t, g):
    return {'type': 'acceleration', 't': t, 'hz': 50, 'placement': 'wrist', 'values': g.tolist()}


def moving(rng, sd=0.25):
    return np.array([0, 0, 1.0]) + rng.normal(0, sd, (75, 3))


def test_heart_rate_alone_is_never_called_stable(models):
    """WHOOP or Fitbit broadcast: a rate and nothing else, whatever its value."""
    _, outs = run(models, 300, lambda i, t: [hr(t, 190 if i > 150 else 60)])
    assert {o['ml_health_state'] for o in outs} == {NOT_ASSESSED}
    assert all(o['checks'] == [] and o['alert_level'] == 'none' for o in outs)


def test_a_chest_strap_with_contact_and_beats_raises_nothing_when_taken_off(models):
    def strap(i, t):
        if i < 60:
            return [hr(t, 75, contact=True), {'type': 'rr_interval', 't': t, 'values': [800]}]
        return [hr(t, 0, contact=False)]
    _, outs = run(models, 160, strap)
    assert {o['ml_health_state'] for o in outs} <= {NOT_ASSESSED, LIMITED}


def test_low_oxygen_is_reported_and_normal_oxygen_is_limited(models):
    def oximeter(i, t):
        return [hr(t), {'type': 'spo2', 't': t, 'value': 97 if i < 40 else 80}]
    _, outs = run(models, 100, oximeter)
    assert outs[30]['ml_health_state'] == LIMITED and outs[30]['checks'] == ['ASPIRATION_HYPOXIA']
    assert outs[-1]['ml_health_state'] == 'ASPIRATION_HYPOXIA' and outs[-1]['alert_level'] == 'critical'


def test_wrist_movement_turns_on_the_fall_check_and_a_gap_turns_it_off(models):
    rng = np.random.default_rng(0)
    rt, outs = run(models, 40, lambda i, t: [hr(t), wrist(t, moving(rng, 0.05))])
    assert outs[-1]['ml_health_state'] == LIMITED and 'CONCUSSIVE_STASIS' in outs[-1]['checks']
    assert 'CARDIAC_ARREST' not in outs[-1]['checks']            # the device never said it has skin contact
    _, outs = run(models, 1, lambda i, t: [hr(t)], start=100, rt=rt)
    assert outs[-1]['ml_health_state'] == NOT_ASSESSED


def test_a_silent_sensor_on_a_still_wrist_is_not_a_cardiac_arrest(models):
    """No reading is not the same as no pulse: only a device that reports contact can support that rule."""
    rng = np.random.default_rng(1)
    _, outs = run(models, 200, lambda i, t: [wrist(t, moving(rng, 0.002))] + ([hr(t)] if i < 40 else []))
    assert all(o['ml_health_state'] != 'CARDIAC_ARREST' for o in outs)


def test_no_pulse_with_reported_contact_on_a_still_wrist_is_a_cardiac_arrest(models):
    rng = np.random.default_rng(1)
    _, outs = run(models, 120, lambda i, t: [wrist(t, moving(rng, 0.002)), hr(t, 70 if i < 40 else 0, contact=True)])
    assert outs[-1]['ml_health_state'] == 'CARDIAC_ARREST'


def test_a_position_only_step_does_not_break_skin_contact(models):
    def mixed(i, t):
        return [hr(t, contact=True)] if i % 2 else [{'type': 'location', 't': t, 'lat': 13, 'lng': 80}]
    rt, _ = run(models, 60, mixed)
    assert rt.fusion.contact_since == pytest.approx((T0 // 1500 + 1) * 1.5)
