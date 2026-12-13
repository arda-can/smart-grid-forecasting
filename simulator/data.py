"""Veri kaynakları ve veri sağlık kontrolü.

Uzun format sözleşmesi: sütunlar = meter_id (str), ts (UTC tz-aware), kwh (float).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
import pandas as pd

COLUMNS = ["meter_id", "ts", "kwh"]


def load_readings(path: str | Path, start: str | None = None, end: str | None = None) -> pd.DataFrame:
    """scripts/prepare_london.py çıktısını (parquet/csv) okur."""
    path = Path(path)
    df = pd.read_parquet(path) if path.suffix == ".parquet" else pd.read_csv(path)
    missing = set(COLUMNS) - set(df.columns)
    if missing:
        raise ValueError(f"{path}: eksik sütunlar {missing}")
    df = df[COLUMNS].copy()
    df["ts"] = pd.to_datetime(df["ts"], utc=True)
    df["meter_id"] = df["meter_id"].astype(str)
    if start:
        df = df[df["ts"] >= pd.Timestamp(start, tz="UTC")]
    if end:
        df = df[df["ts"] < pd.Timestamp(end, tz="UTC")]
    return df.dropna(subset=["kwh"]).sort_values(["ts", "meter_id"]).reset_index(drop=True)


def synthetic_readings(
    n_meters: int = 50,
    start: str = "2013-01-01",
    days: int = 14,
    freq_minutes: int = 30,
    seed: int = 42,
) -> pd.DataFrame:
    """SADECE duman testi (smoke test) için gerçekçi-görünümlü sentetik yük.

    Günlük çift tepe (sabah/akşam), hafta sonu kayması, AR(1) gürültü ve hane bazlı ölçek içerir.
    Model/hava deneyleri için KULLANILMAZ — bkz. docs/00_mevcut_analiz_raporu.md (sentetik veri dersi).
    """
    rng = np.random.default_rng(seed)
    ts = pd.date_range(start, periods=days * 24 * 60 // freq_minutes, freq=f"{freq_minutes}min", tz="UTC")
    hour = ts.hour.to_numpy() + ts.minute.to_numpy() / 60
    weekend = (ts.day_of_week.to_numpy() >= 5).astype(float)
    step_h = freq_minutes / 60

    def bump(center, width):
        return np.exp(-0.5 * ((hour - center) / width) ** 2)

    profile = 0.25 + 0.6 * bump(7.5 + weekend * 1.5, 1.2) + 1.0 * bump(19.0, 2.0)
    frames = []
    for i in range(n_meters):
        scale = rng.lognormal(0, 0.4)
        noise = np.zeros(len(ts))
        eps = rng.normal(0, 0.15, len(ts))
        for t in range(1, len(ts)):
            noise[t] = 0.8 * noise[t - 1] + eps[t]
        kw = np.clip(scale * profile * (1 + noise), 0.02, None)
        frames.append(pd.DataFrame({"meter_id": f"SYN{i:04d}", "ts": ts, "kwh": kw * step_h}))
    return pd.concat(frames).sort_values(["ts", "meter_id"]).reset_index(drop=True)


@dataclass
class SanityReport:
    """Bir zaman serisinin 'gerçek fiziksel ölçüm' gibi davranıp davranmadığını kaba olarak sınar.

    Staj veri setinde (iiot_smart_grid_dataset.csv) tüm bu değerler ~0 çıktı -> veri i.i.d. rastgele.
    """

    acf_lag1: float  # ardışık okumalar arası otokorelasyon (gerçek yükte genelde > 0.5)
    acf_lag_day: float  # 24 saat önceki aynı aralıkla korelasyon
    daily_profile_ratio: float  # saatlik ortalamaların max/min oranı (gerçek hanede >> 1)
    n_meters: int
    n_rows: int

    @property
    def passed(self) -> bool:
        return self.acf_lag1 > 0.3 and self.acf_lag_day > 0.1 and self.daily_profile_ratio > 1.3

    def as_dict(self) -> dict:
        return asdict(self) | {"passed": self.passed}


def sanity_report(df: pd.DataFrame, freq_minutes: int = 30) -> SanityReport:
    lag_day = 24 * 60 // freq_minutes
    acf1, acfd = [], []
    for _, g in df.sort_values("ts").groupby("meter_id"):
        s = g.set_index("ts")["kwh"]
        if len(s) > lag_day * 3:
            acf1.append(s.autocorr(1))
            acfd.append(s.autocorr(lag_day))
    hourly = df.groupby(df["ts"].dt.hour)["kwh"].mean()
    lo = max(float(hourly.min()), 1e-9)
    return SanityReport(
        acf_lag1=float(np.nanmedian(acf1)) if acf1 else float("nan"),
        acf_lag_day=float(np.nanmedian(acfd)) if acfd else float("nan"),
        daily_profile_ratio=float(hourly.max()) / lo,
        n_meters=int(df["meter_id"].nunique()),
        n_rows=len(df),
    )
