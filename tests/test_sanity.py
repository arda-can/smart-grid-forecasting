"""Staj veri setinden çıkan ders: i.i.d. rastgele veri sağlık kontrolünden geçmemeli."""

import numpy as np
import pandas as pd

from simulator.data import sanity_report, synthetic_readings


def iid_uniform(n_meters=10, days=30, seed=0):
    rng = np.random.default_rng(seed)
    ts = pd.date_range("2023-01-01", periods=days * 48, freq="30min", tz="UTC")
    return pd.concat(
        pd.DataFrame({"meter_id": f"M{i}", "ts": ts, "kwh": rng.uniform(0.5, 5, len(ts))}) for i in range(n_meters)
    )


def test_iid_uniform_fails_sanity():
    rep = sanity_report(iid_uniform())
    assert not rep.passed
    assert abs(rep.acf_lag1) < 0.1 and abs(rep.acf_lag_day) < 0.1


def test_structured_load_passes_sanity():
    rep = sanity_report(synthetic_readings(n_meters=10, days=30))
    assert rep.passed, rep
