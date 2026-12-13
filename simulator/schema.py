"""Mesaj şeması: oluşturma, serileştirme ve doğrulama."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path

SCHEMA_PATH = Path(__file__).parent / "schemas" / "meter_reading.v1.json"
SCHEMA_VERSION = 1


def iso_utc(dt: datetime) -> str:
    """UTC datetime -> '2013-01-01T00:30:00Z'. Naive datetime UTC kabul edilir."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def build_message(
    meter_id: str,
    ts: datetime,
    kwh: float,
    voltage: float,
    *,
    event_id: str | None = None,
    sent_at: datetime | None = None,
) -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "event_id": event_id or str(uuid.uuid4()),
        "meter_id": meter_id,
        "ts": iso_utc(ts),
        "kwh": round(float(kwh), 4),
        "voltage": round(float(voltage), 2),
        "sent_at": iso_utc(sent_at or datetime.now(UTC)),
    }


def encode(msg: dict) -> bytes:
    return json.dumps(msg, separators=(",", ":")).encode()


@lru_cache(maxsize=1)
def load_schema() -> dict:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _validator():
    from jsonschema import Draft202012Validator, FormatChecker

    return Draft202012Validator(load_schema(), format_checker=FormatChecker())


def validate(raw: bytes | str | dict) -> list[str]:
    """Hata listesi döndürür; boş liste = geçerli. Consumer DLQ kararını buna göre verir."""
    if isinstance(raw, dict):
        obj = raw
    else:
        try:
            obj = json.loads(raw)
        except (json.JSONDecodeError, UnicodeDecodeError) as e:
            return [f"invalid json: {e}"]
    if not isinstance(obj, dict):
        return ["payload is not an object"]
    return [e.message for e in _validator().iter_errors(obj)]
