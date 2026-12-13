"""Anomali enjeksiyonu.

Her sayaç için en fazla bir aktif anomali bölümü (episode) tutulur. Bölüm bittiğinde gerçek etiket
(ground truth) `Label` olarak döner ve anomaly_labels tablosuna yazılır. Aşama 6'da tespit
yöntemlerinin precision/recall değerleri bu etiketlere göre ölçülür.

Türler:
  zero         arıza: N okuma boyunca 0 kWh
  spike        ani sıçrama: 1-2 okuma, değer x5-x10
  freeze       sayaç donması: N okuma boyunca aynı değerin tekrarı
  negative     sensör hatası: tek okuma, negatif değer
  night_theft  kaçak: K gece boyunca 00:00-05:59 UTC arası sabit ek yük
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime

import numpy as np

ANOMALY_TYPES = ("zero", "spike", "freeze", "negative", "night_theft")

# Sayaç başına, simüle gün başına başlama olasılığı
DEFAULT_DAILY_RATES = {
    "zero": 0.010,
    "spike": 0.030,
    "freeze": 0.010,
    "negative": 0.005,
    "night_theft": 0.004,
}

NIGHT_HOURS = range(0, 6)


@dataclass
class Label:
    anomaly_id: str
    meter_id: str
    anomaly_type: str
    start_ts: datetime
    end_ts: datetime
    n_readings: int
    params: dict


@dataclass
class _Episode:
    anomaly_type: str
    remaining: int  # night_theft için: kalan gece sayısı
    params: dict
    anomaly_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    start_ts: datetime | None = None
    end_ts: datetime | None = None
    n_readings: int = 0
    in_night: bool = False

    def touch(self, ts: datetime) -> None:
        if self.start_ts is None:
            self.start_ts = ts
        self.end_ts = ts
        self.n_readings += 1


class AnomalyInjector:
    def __init__(
        self,
        rng: np.random.Generator,
        steps_per_day: int = 48,
        daily_rates: dict[str, float] | None = None,
    ):
        self.rng = rng
        self.steps_per_day = steps_per_day
        self.daily_rates = dict(DEFAULT_DAILY_RATES if daily_rates is None else daily_rates)
        self._active: dict[str, _Episode] = {}

    # ---- genel API ---------------------------------------------------------
    def apply(self, meter_id: str, ts: datetime, kwh: float) -> tuple[float, Label | None]:
        """Okumayı (gerekirse) bozar. Biten bölüm varsa etiketini döndürür."""
        ep = self._active.get(meter_id)
        if ep is None:
            ep = self._maybe_start(meter_id, ts, kwh)
            if ep is None:
                return kwh, None
        return self._step(meter_id, ep, ts, kwh)

    def force(self, meter_id: str, anomaly_type: str, **params) -> None:
        """Bir sonraki okumadan itibaren belirli bir anomaliyi başlat (test ve demo için)."""
        self._active[meter_id] = self._new_episode(anomaly_type, **params)

    def flush(self) -> list[Label]:
        """Simülasyon sonunda açık kalan bölümleri kapat."""
        labels = [self._label(m, ep) for m, ep in self._active.items() if ep.n_readings > 0]
        self._active.clear()
        return labels

    # ---- iç mantık ---------------------------------------------------------
    def _maybe_start(self, meter_id: str, ts: datetime, kwh: float) -> _Episode | None:
        for atype in ANOMALY_TYPES:
            rate = self.daily_rates.get(atype, 0.0)
            if rate <= 0:
                continue
            if atype == "night_theft":
                # Sadece gece başlangıcında denenir; olasılık zaten günlük
                if not (ts.hour == 0 and ts.minute == 0) or self.rng.random() >= rate:
                    continue
            elif self.rng.random() >= rate / self.steps_per_day:
                continue
            ep = self._new_episode(atype)
            self._active[meter_id] = ep
            return ep
        return None

    def _new_episode(self, atype: str, **params) -> _Episode:
        if atype not in ANOMALY_TYPES:
            raise ValueError(f"bilinmeyen anomali türü: {atype}")
        r = self.rng
        spd = self.steps_per_day
        if atype == "zero":
            n = params.get("duration", int(r.integers(spd // 8, spd + 1)))  # 3-24 saat
            return _Episode(atype, n, {"duration": n})
        if atype == "spike":
            n = params.get("duration", int(r.integers(1, 3)))
            mult = params.get("multiplier", float(r.uniform(5, 10)))
            return _Episode(atype, n, {"duration": n, "multiplier": round(mult, 2)})
        if atype == "freeze":
            n = params.get("duration", int(r.integers(spd // 6, spd + 1)))  # 4-24 saat
            return _Episode(atype, n, {"duration": n})
        if atype == "negative":
            return _Episode(atype, 1, {"duration": 1})
        # night_theft: yarım saatte 0.5-1.5 kWh ek yük (~1-3 kW)
        nights = params.get("nights", int(r.integers(2, 6)))
        extra = params.get("extra_kwh", float(r.uniform(0.5, 1.5)) * 48 / spd)
        return _Episode(atype, nights, {"nights": nights, "extra_kwh": round(extra, 3)})

    def _step(self, meter_id: str, ep: _Episode, ts: datetime, kwh: float) -> tuple[float, Label | None]:
        t = ep.anomaly_type
        if t == "night_theft":
            is_night = ts.hour in NIGHT_HOURS
            if is_night:
                ep.in_night = True
                ep.touch(ts)
                return kwh + ep.params["extra_kwh"], None
            if ep.in_night:  # bir gece bitti
                ep.in_night = False
                ep.remaining -= 1
                if ep.remaining <= 0:
                    return kwh, self._close(meter_id, ep)
            return kwh, None

        if t == "zero":
            out = 0.0
        elif t == "spike":
            out = max(kwh, 0.1) * ep.params["multiplier"]
        elif t == "freeze":
            ep.params.setdefault("frozen_value", round(float(kwh), 4))
            out = ep.params["frozen_value"]
        else:  # negative
            out = -abs(kwh) if kwh != 0 else -0.1
        ep.touch(ts)
        ep.remaining -= 1
        label = self._close(meter_id, ep) if ep.remaining <= 0 else None
        return out, label

    def _close(self, meter_id: str, ep: _Episode) -> Label:
        del self._active[meter_id]
        return self._label(meter_id, ep)

    @staticmethod
    def _label(meter_id: str, ep: _Episode) -> Label:
        return Label(
            anomaly_id=ep.anomaly_id,
            meter_id=meter_id,
            anomaly_type=ep.anomaly_type,
            start_ts=ep.start_ts,
            end_ts=ep.end_ts,
            n_readings=ep.n_readings,
            params=ep.params,
        )
