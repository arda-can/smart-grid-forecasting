"""Hızlandırılmış zamanla geçmiş veriyi oynatma + gerçekçilik bozulmaları (geç / tekrar / bozuk mesaj)."""

from __future__ import annotations

import heapq
import itertools
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

import numpy as np
import pandas as pd

from .anomalies import AnomalyInjector, Label
from .schema import build_message, encode

log = logging.getLogger(__name__)


@dataclass
class ChaosConfig:
    duplicate_rate: float = 0.01  # aynı mesajın (aynı event_id) tekrar gönderilmesi
    late_rate: float = 0.005  # mesajın geç gelmesi
    late_max_minutes: int = 360  # en fazla kaç SİMÜLE dakika geç
    malformed_rate: float = 0.001  # şemaya uymayan mesaj -> Aşama 2'de DLQ'ya düşmeli


@dataclass
class Stats:
    readings: int = 0
    sent: int = 0
    duplicates: int = 0
    late: int = 0
    malformed: int = 0
    labels: int = 0


class Sink:
    """Mesaj çıkışı arayüzü."""

    def send(self, key: str, value: bytes) -> None: ...
    def poll(self) -> None: ...
    def flush(self) -> None: ...


class LabelSink:
    def write(self, labels: list[Label]) -> None: ...
    def close(self) -> None: ...


def voltage_for(rng: np.random.Generator, meter_offset: float, kwh: float, step_h: float) -> float:
    """London verisinde voltaj yok -> sentezlenir: 230V + sayaç sapması + gürültü - yük kaynaklı düşüm."""
    kw = max(kwh, 0.0) / step_h
    return float(230.0 + meter_offset + rng.normal(0, 1.2) - 0.6 * kw)


MALFORMED_VARIANTS = (
    lambda m: b"{not json",
    lambda m: encode({k: v for k, v in m.items() if k != "kwh"}),  # zorunlu alan eksik
    lambda m: encode(m | {"kwh": str(m["kwh"])}),  # yanlış tip
    lambda m: encode(m | {"ts": "dün akşam"}),  # bozuk zaman
)


class Replayer:
    def __init__(
        self,
        readings: pd.DataFrame,
        sink: Sink,
        label_sink: LabelSink,
        injector: AnomalyInjector,
        *,
        speed: float = 1800.0,
        freq_minutes: int = 30,
        chaos: ChaosConfig | None = None,
        rng: np.random.Generator | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        log_every_s: float = 5.0,
    ):
        self.df = readings
        self.sink = sink
        self.label_sink = label_sink
        self.injector = injector
        self.speed = speed  # 1 gerçek saniye = speed simüle saniye (1800 -> 30 dk)
        self.step_h = freq_minutes / 60
        self.chaos = chaos or ChaosConfig()
        self.rng = rng or np.random.default_rng()
        self.clock = clock
        self.sleep = sleep
        self.log_every_s = log_every_s
        self.stats = Stats()
        self._late: list[tuple[pd.Timestamp, int, str, bytes]] = []  # (çıkış simüle zamanı, sıra, key, value)
        self._seq = itertools.count()
        self._offsets: dict[str, float] = {}

    def run(self, max_steps: int | None = None) -> Stats:
        if self.df.empty:
            log.warning("oynatılacak veri yok")
            return self.stats
        sim0: pd.Timestamp = self.df["ts"].iloc[0]
        real0 = self.clock()
        last_log, last_sent = real0, 0

        for step, (ts, group) in enumerate(self.df.groupby("ts", sort=True)):
            if max_steps is not None and step >= max_steps:
                break
            # Hız kontrolü: bu simüle zamanın gerçek zamandaki karşılığına kadar bekle
            target = real0 + (ts - sim0).total_seconds() / self.speed
            delay = target - self.clock()
            if delay > 0:
                self.sleep(delay)

            self._release_late(ts)
            labels: list[Label] = []
            for meter_id, kwh in zip(group["meter_id"].to_numpy(), group["kwh"].to_numpy(), strict=True):
                label = self._emit_reading(meter_id, ts.to_pydatetime(), float(kwh))
                if label:
                    labels.append(label)
            if labels:
                self.label_sink.write(labels)
                self.stats.labels += len(labels)
            self.sink.poll()

            now = self.clock()
            if now - last_log >= self.log_every_s:
                rate = (self.stats.sent - last_sent) / (now - last_log)
                log.info(
                    "sim=%s  gönderilen=%d  hız=%.0f msg/s  etiket=%d", ts, self.stats.sent, rate, self.stats.labels
                )
                last_log, last_sent = now, self.stats.sent

        self._release_late(None)  # kalan geç mesajları boşalt
        tail = self.injector.flush()
        if tail:
            self.label_sink.write(tail)
            self.stats.labels += len(tail)
        self.sink.flush()
        self.label_sink.close()
        return self.stats

    # ------------------------------------------------------------------
    def _emit_reading(self, meter_id: str, ts: datetime, kwh: float) -> Label | None:
        self.stats.readings += 1
        kwh_out, label = self.injector.apply(meter_id, ts, kwh)
        off = self._offsets.setdefault(meter_id, float(self.rng.normal(0, 3)))
        msg = build_message(meter_id, ts, kwh_out, voltage_for(self.rng, off, kwh_out, self.step_h))
        c, r = self.chaos, self.rng

        if r.random() < c.malformed_rate:
            variant = MALFORMED_VARIANTS[int(r.integers(len(MALFORMED_VARIANTS)))]
            self._send(meter_id, variant(msg))
            self.stats.malformed += 1
            return label

        value = encode(msg)
        if r.random() < c.late_rate:
            lo = int(self.step_h * 60)
            minutes = int(r.integers(lo, max(lo, c.late_max_minutes) + 1))
            release = pd.Timestamp(ts) + pd.Timedelta(minutes=minutes)
            heapq.heappush(self._late, (release, next(self._seq), meter_id, value))
            self.stats.late += 1
        else:
            self._send(meter_id, value)

        if r.random() < c.duplicate_rate:
            self._send(meter_id, value)  # aynı event_id ile yeniden gönderim (at-least-once)
            self.stats.duplicates += 1
        return label

    def _release_late(self, now: pd.Timestamp | None) -> None:
        while self._late and (now is None or self._late[0][0] <= now):
            _, _, key, value = heapq.heappop(self._late)
            self._send(key, value)

    def _send(self, key: str, value: bytes) -> None:
        self.sink.send(key, value)
        self.stats.sent += 1
