"""Komut satırı: python -m simulator --help"""

from __future__ import annotations

import argparse
import logging
import os
from datetime import UTC, datetime

import numpy as np

from .anomalies import DEFAULT_DAILY_RATES, AnomalyInjector
from .data import load_readings, sanity_report, synthetic_readings
from .replay import ChaosConfig, Replayer
from .sinks import JsonlLabelSink, KafkaSink, MemorySink, PostgresLabelSink


def env(name: str, default: str | None = None) -> str | None:
    return os.environ.get(name, default)


def parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="simulator", description="Akıllı sayaç simülatörü")
    p.add_argument("--data", default=env("SIM_DATA_PATH", "data/processed/london_subset.parquet"))
    p.add_argument(
        "--synthetic",
        action="store_true",
        default=env("SIM_SYNTHETIC", "0") == "1",
        help="Gerçek veri yerine sentetik yük üret (SADECE duman testi)",
    )
    p.add_argument("--n-meters", type=int, default=100, help="--synthetic için hane sayısı")
    p.add_argument("--days", type=int, default=14, help="--synthetic için gün sayısı")
    p.add_argument("--start", default=env("SIM_START"), help="Oynatma başlangıcı (UTC), ör. 2013-01-01")
    p.add_argument("--end", default=env("SIM_END"))
    p.add_argument(
        "--speed",
        type=float,
        default=float(env("SIM_SPEED", "1800")),
        help="1 gerçek sn = kaç simüle sn (1800 = 30 dk)",
    )
    p.add_argument("--bootstrap", default=env("KAFKA_BOOTSTRAP", "localhost:19092"))
    p.add_argument("--topic", default=env("KAFKA_TOPIC", "meter.readings"))
    p.add_argument("--db", default=env("DATABASE_URL"), help="Etiketler için Postgres DSN (yoksa JSONL)")
    p.add_argument("--labels-dir", default="data/labels")
    p.add_argument("--anomaly-scale", type=float, default=1.0, help="Tüm anomali oranlarını çarpar (0 = kapalı)")
    p.add_argument("--duplicate-rate", type=float, default=0.01)
    p.add_argument("--late-rate", type=float, default=0.005)
    p.add_argument("--malformed-rate", type=float, default=0.001)
    p.add_argument("--max-steps", type=int, default=None, help="En fazla kaç zaman adımı oynatılsın")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--dry-run", action="store_true", help="Kafka'ya göndermeden hızı ve sayıları raporla")
    return p.parse_args(argv)


def main(argv=None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    log = logging.getLogger("simulator")
    a = parse_args(argv)
    rng = np.random.default_rng(a.seed)
    run_id = datetime.now(UTC).strftime("run_%Y%m%dT%H%M%SZ")

    if a.synthetic:
        log.warning("SENTETİK veri kullanılıyor — yalnızca duman testi içindir.")
        df = synthetic_readings(n_meters=a.n_meters, days=a.days, start=a.start or "2013-01-01", seed=a.seed)
    else:
        df = load_readings(a.data, a.start, a.end)
    rep = sanity_report(df)
    log.info(
        "veri: %d satır, %d sayaç, %s → %s | sağlık: %s",
        len(df),
        df["meter_id"].nunique(),
        df["ts"].min(),
        df["ts"].max(),
        rep.as_dict(),
    )
    if not rep.passed:
        log.warning("Veri sağlık kontrolünü GEÇEMEDİ: seri rastgele gürültü gibi davranıyor olabilir.")

    freq = int(df.groupby("meter_id")["ts"].diff().dt.total_seconds().median() // 60) or 30
    injector = AnomalyInjector(
        rng,
        steps_per_day=24 * 60 // freq,
        daily_rates={k: v * a.anomaly_scale for k, v in DEFAULT_DAILY_RATES.items()},
    )
    sink = MemorySink(keep=False) if a.dry_run else KafkaSink(a.bootstrap, a.topic)
    if a.db and not a.dry_run:
        label_sink = PostgresLabelSink(a.db, run_id)
    else:
        label_sink = JsonlLabelSink(a.labels_dir, run_id)
    chaos = ChaosConfig(a.duplicate_rate, a.late_rate, malformed_rate=a.malformed_rate)

    log.info("run_id=%s hız=x%.0f hedef=%s", run_id, a.speed, "dry-run" if a.dry_run else f"{a.bootstrap}/{a.topic}")
    stats = Replayer(df, sink, label_sink, injector, speed=a.speed, freq_minutes=freq, chaos=chaos, rng=rng).run(
        a.max_steps
    )
    log.info("bitti: %s", stats)


if __name__ == "__main__":
    main()
