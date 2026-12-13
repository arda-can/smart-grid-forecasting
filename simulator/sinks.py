"""Çıkış noktaları: Kafka/Redpanda, Postgres etiket tablosu, JSONL ve test/dry-run sink'leri."""

from __future__ import annotations

import json
import logging
from dataclasses import asdict
from pathlib import Path

from .anomalies import Label
from .replay import LabelSink, Sink

log = logging.getLogger(__name__)


class KafkaSink(Sink):
    def __init__(self, bootstrap: str, topic: str):
        from confluent_kafka import Producer

        self.topic = topic
        self.errors = 0
        self.producer = Producer(
            {
                "bootstrap.servers": bootstrap,
                "enable.idempotence": True,  # broker tarafında üretici tekrarlarını önler
                "acks": "all",
                "linger.ms": 20,
                "batch.num.messages": 10000,
                "compression.type": "lz4",
                "queue.buffering.max.messages": 500000,
            }
        )

    def _on_delivery(self, err, msg) -> None:
        if err is not None:
            self.errors += 1
            if self.errors <= 10 or self.errors % 1000 == 0:
                log.error("teslim hatası (%d): %s", self.errors, err)

    def send(self, key: str, value: bytes) -> None:
        while True:
            try:
                self.producer.produce(self.topic, key=key.encode(), value=value, on_delivery=self._on_delivery)
                return
            except BufferError:  # yerel kuyruk dolu -> boşalt ve tekrar dene
                self.producer.poll(0.1)

    def poll(self) -> None:
        self.producer.poll(0)

    def flush(self) -> None:
        remaining = self.producer.flush(30)
        if remaining:
            log.error("%d mesaj gönderilemedi", remaining)


class MemorySink(Sink):
    """Testler ve --dry-run için."""

    def __init__(self, keep: bool = True):
        self.keep = keep
        self.messages: list[tuple[str, bytes]] = []
        self.count = 0

    def send(self, key: str, value: bytes) -> None:
        self.count += 1
        if self.keep:
            self.messages.append((key, value))

    def poll(self) -> None:
        pass

    def flush(self) -> None:
        pass


def _label_row(lb: Label, run_id: str) -> dict:
    d = asdict(lb)
    d["start_ts"] = lb.start_ts.isoformat()
    d["end_ts"] = lb.end_ts.isoformat()
    d["run_id"] = run_id
    return d


class PostgresLabelSink(LabelSink):
    SQL = """
        INSERT INTO anomaly_labels
            (anomaly_id, meter_id, anomaly_type, start_ts, end_ts, n_readings, params, run_id)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (anomaly_id) DO NOTHING
    """

    def __init__(self, dsn: str, run_id: str):
        import psycopg

        self.run_id = run_id
        self.conn = psycopg.connect(dsn, autocommit=True)

    def write(self, labels: list[Label]) -> None:
        with self.conn.cursor() as cur:
            cur.executemany(
                self.SQL,
                [
                    (
                        lb.anomaly_id,
                        lb.meter_id,
                        lb.anomaly_type,
                        lb.start_ts,
                        lb.end_ts,
                        lb.n_readings,
                        json.dumps(lb.params),
                        self.run_id,
                    )
                    for lb in labels
                ],
            )

    def close(self) -> None:
        self.conn.close()


class JsonlLabelSink(LabelSink):
    """DB yoksa etiketleri dosyaya yazar (data/labels/<run_id>.jsonl)."""

    def __init__(self, directory: str | Path, run_id: str):
        self.run_id = run_id
        path = Path(directory)
        path.mkdir(parents=True, exist_ok=True)
        self.path = path / f"{run_id}.jsonl"
        self.fh = self.path.open("a", encoding="utf-8")

    def write(self, labels: list[Label]) -> None:
        for lb in labels:
            self.fh.write(json.dumps(_label_row(lb, self.run_id)) + "\n")
        self.fh.flush()

    def close(self) -> None:
        self.fh.close()


class MemoryLabelSink(LabelSink):
    def __init__(self):
        self.labels: list[Label] = []

    def write(self, labels: list[Label]) -> None:
        self.labels.extend(labels)

    def close(self) -> None:
        pass
