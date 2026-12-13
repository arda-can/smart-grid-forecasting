"""London Smart Meters (Low Carbon London) verisinden temiz bir alt küme üretir.

Desteklenen girdiler (indirdiğin dosyaları data/raw/ altına koy):
  * Kaggle "Smart meters in London" -> halfhourly_dataset/block_*.csv
      sütunlar: LCLid, tstp, energy(kWh/hh)
  * London Datastore orijinal LCL CSV'leri
      sütunlar: LCLid, stdorToU, DateTime, KWH/hh (per half hour), Acorn, Acorn_grouped

Örnek:
  uv run python scripts/prepare_london.py data/raw/block_0.csv data/raw/block_1.csv \
      --start 2013-01-01 --end 2014-01-01 --n-meters 100

Çıktı: data/processed/london_subset.parquet (meter_id, ts[UTC], kwh) + aynı ada sahip .report.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from simulator.data import sanity_report

FREQ = "30min"


def read_any(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path, low_memory=False)
    df.columns = [c.strip() for c in df.columns]
    cols = {c.lower(): c for c in df.columns}
    ts_col = cols.get("tstp") or cols.get("datetime")
    kwh_col = next((c for c in df.columns if c.lower().startswith(("energy(kwh", "kwh/hh"))), None)
    if not ts_col or not kwh_col or "LCLid" not in df.columns:
        raise ValueError(f"{path}: tanınmayan format, sütunlar={list(df.columns)}")
    out = pd.DataFrame(
        {
            "meter_id": df["LCLid"].astype(str),
            "ts": df[ts_col].astype(str).str.strip(),
            "kwh": pd.to_numeric(df[kwh_col], errors="coerce"),  # 'Null' -> NaN
        }
    )
    if "stdorToU" in df.columns:
        out["tariff"] = df["stdorToU"].astype(str)
    return out


def dst_diagnostics(df: pd.DataFrame) -> dict:
    """Saat dilimi varsayımını sınar.

    Zaman damgaları yerel saat (Europe/London) olsaydı, mart sonunda 01:00-01:30 boşluğu ve ekim sonunda
    aynı (meter_id, ts) için çift kayıtlar beklenirdi. UTC ise bu desen görülmez.
    """
    t = df["ts"]
    dup = int(df.duplicated(["meter_id", "ts"]).sum())
    oct_dup = int(df[(t.dt.month == 10) & (t.dt.hour == 1)].duplicated(["meter_id", "ts"]).sum())
    march_1am = df[(t.dt.month == 3) & (t.dt.day >= 25) & (t.dt.day_of_week == 6) & (t.dt.hour == 1)]
    return {"duplicate_rows": dup, "october_1am_duplicates": oct_dup, "march_last_sunday_1am_rows": len(march_1am)}


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("inputs", nargs="+", type=Path)
    p.add_argument("--out", type=Path, default=Path("data/processed/london_subset.parquet"))
    p.add_argument("--start", default="2013-01-01")
    p.add_argument("--end", default="2014-01-01")
    p.add_argument("--n-meters", type=int, default=100)
    p.add_argument("--min-coverage", type=float, default=0.95, help="Pencerede gereken min. veri oranı")
    p.add_argument("--max-gap", type=int, default=2, help="Bu kadar ardışık eksik okumaya kadar enterpolasyon")
    p.add_argument("--source-tz", default="UTC", help="Girdi zaman damgalarının saat dilimi (ör. Europe/London)")
    p.add_argument("--tariff", default="Std", help="Sadece bu tarifedeki haneler (Std / ToU / all)")
    p.add_argument("--seed", type=int, default=42)
    a = p.parse_args()

    raw = pd.concat([read_any(f) for f in a.inputs], ignore_index=True)
    report: dict = {"input_rows": len(raw), "input_meters": int(raw["meter_id"].nunique())}

    ts = pd.to_datetime(raw["ts"], errors="coerce")
    if a.source_tz.upper() == "UTC":
        raw["ts"] = ts.dt.tz_localize("UTC")
    else:  # yerel saat -> UTC; belirsiz/var olmayan saatler NaT olur ve atılır
        raw["ts"] = ts.dt.tz_localize(a.source_tz, ambiguous="NaT", nonexistent="NaT").dt.tz_convert("UTC")
    raw = raw.dropna(subset=["ts"])
    report["dst_diagnostics"] = dst_diagnostics(raw)

    if "tariff" in raw.columns and a.tariff.lower() != "all":
        raw = raw[raw["tariff"] == a.tariff]
    start, end = pd.Timestamp(a.start, tz="UTC"), pd.Timestamp(a.end, tz="UTC")
    raw = raw[(raw["ts"] >= start) & (raw["ts"] < end)]
    raw = raw.drop_duplicates(["meter_id", "ts"], keep="first")

    # Aykırı değerler: negatif ve hane bazında fiziksel olarak şüpheli tepe değerleri -> NaN
    neg = raw["kwh"] < 0
    q999 = raw.groupby("meter_id")["kwh"].transform(lambda s: s.quantile(0.999))
    hi = raw["kwh"] > np.maximum(q999 * 3, 5.0)  # 5 kWh / 30 dk = 10 kW sürekli
    report["outliers"] = {"negative": int(neg.sum()), "extreme_high": int(hi.sum())}
    raw.loc[neg | hi, "kwh"] = np.nan

    # Kapsama: pencerede yeterli verisi olan hanelerden rastgele seç
    expected = int((end - start) / pd.Timedelta(FREQ))
    coverage = raw.dropna(subset=["kwh"]).groupby("meter_id").size() / expected
    eligible = coverage[coverage >= a.min_coverage].index.to_numpy()
    report["eligible_meters"] = len(eligible)
    if len(eligible) == 0:
        sys.exit(f"Kapsama >= {a.min_coverage} olan hane yok. --start/--end veya --min-coverage değiştir.")
    rng = np.random.default_rng(a.seed)
    chosen = rng.choice(eligible, size=min(a.n_meters, len(eligible)), replace=False)

    # Tam ızgaraya yeniden indeksle, kısa boşlukları enterpole et, uzun boşlukları bırak
    grid = pd.date_range(start, end, freq=FREQ, inclusive="left")
    parts, filled = [], 0
    for m in sorted(chosen):
        s = raw[raw["meter_id"] == m].set_index("ts")["kwh"].reindex(grid)
        before = s.isna().sum()
        s = s.interpolate(limit=a.max_gap, limit_area="inside")
        filled += int(before - s.isna().sum())
        parts.append(pd.DataFrame({"meter_id": m, "ts": grid, "kwh": s.to_numpy()}))
    out = pd.concat(parts, ignore_index=True)
    report["interpolated"] = filled
    report["remaining_missing"] = int(out["kwh"].isna().sum())  # simülatör bunları göndermez (gerçek eksik veri)
    out = out.dropna(subset=["kwh"])

    report["sanity"] = sanity_report(out).as_dict()
    report.update(output_rows=len(out), output_meters=int(out["meter_id"].nunique()), window=[a.start, a.end])

    a.out.parent.mkdir(parents=True, exist_ok=True)
    out.to_parquet(a.out, index=False)
    a.out.with_suffix(".report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
