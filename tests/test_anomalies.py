from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from simulator.anomalies import AnomalyInjector

T0 = datetime(2013, 1, 7, 0, 0, tzinfo=UTC)  # pazartesi gece yarısı
STEP = timedelta(minutes=30)


def run(inj, n, kwh=0.4, meter="M1", t0=T0):
    outs, labels = [], []
    for i in range(n):
        out, lb = inj.apply(meter, t0 + i * STEP, kwh)
        outs.append(out)
        if lb:
            labels.append(lb)
    return np.array(outs), labels


@pytest.fixture
def quiet():
    """Kendiliğinden anomali üretmeyen enjektör (sadece force ile)."""
    return AnomalyInjector(np.random.default_rng(0), daily_rates={})


def test_no_anomaly_passthrough(quiet):
    outs, labels = run(quiet, 100)
    assert np.allclose(outs, 0.4) and labels == []


def test_zero(quiet):
    quiet.force("M1", "zero", duration=6)
    outs, labels = run(quiet, 10)
    assert (outs[:6] == 0).all() and np.allclose(outs[6:], 0.4)
    (lb,) = labels
    assert lb.anomaly_type == "zero" and lb.n_readings == 6
    assert lb.start_ts == T0 and lb.end_ts == T0 + 5 * STEP


def test_spike(quiet):
    quiet.force("M1", "spike", duration=1, multiplier=8.0)
    outs, labels = run(quiet, 3)
    assert outs[0] == pytest.approx(3.2) and np.allclose(outs[1:], 0.4)
    assert labels[0].params["multiplier"] == 8.0


def test_freeze_repeats_first_value(quiet):
    quiet.force("M1", "freeze", duration=5)
    outs = []
    for i, v in enumerate([0.31, 0.5, 0.9, 0.2, 0.7, 0.66]):
        out, _ = quiet.apply("M1", T0 + i * STEP, v)
        outs.append(out)
    assert outs[:5] == [0.31] * 5 and outs[5] == 0.66


def test_negative(quiet):
    quiet.force("M1", "negative")
    outs, labels = run(quiet, 2)
    assert outs[0] < 0 and outs[1] == 0.4 and labels[0].n_readings == 1


def test_night_theft_only_at_night(quiet):
    quiet.force("M1", "night_theft", nights=2, extra_kwh=1.0)
    outs, labels = run(quiet, 48 * 3)  # 3 gün
    hours = np.array([(T0 + i * STEP).hour for i in range(48 * 3)])
    night = hours < 6
    day_idx = np.arange(48 * 3) // 48
    affected = night & (day_idx < 2)
    assert np.allclose(outs[affected], 1.4)
    assert np.allclose(outs[~affected], 0.4)
    (lb,) = labels
    assert lb.n_readings == int(affected.sum()) == 24
    assert lb.end_ts.hour == 5 and lb.end_ts.minute == 30


def test_meters_independent(quiet):
    quiet.force("A", "zero", duration=3)
    a, _ = run(quiet, 3, meter="A")
    b, _ = run(quiet, 3, meter="B")
    assert (a == 0).all() and np.allclose(b, 0.4)


def test_random_rates_produce_all_types():
    inj = AnomalyInjector(
        np.random.default_rng(1),
        daily_rates={"zero": 1, "spike": 1, "freeze": 1, "negative": 1, "night_theft": 1},
    )
    labels = []
    for m in range(30):
        _, lbs = run(inj, 48 * 5, meter=f"M{m}")
        labels += lbs
    labels += inj.flush()
    assert {lb.anomaly_type for lb in labels} == {"zero", "spike", "freeze", "negative", "night_theft"}
    assert all(lb.start_ts <= lb.end_ts and lb.n_readings >= 1 for lb in labels)
