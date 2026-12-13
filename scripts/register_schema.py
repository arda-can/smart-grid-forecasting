"""JSON Schema'yı Redpanda Schema Registry'ye kaydeder (subject: meter.readings-value)."""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "simulator" / "schemas" / "meter_reading.v1.json"
REGISTRY = os.environ.get("SCHEMA_REGISTRY_URL", "http://localhost:18081")
SUBJECT = "meter.readings-value"


def main() -> None:
    body = json.dumps({"schemaType": "JSON", "schema": SCHEMA.read_text(encoding="utf-8")}).encode()
    req = urllib.request.Request(
        f"{REGISTRY}/subjects/{SUBJECT}/versions",
        data=body,
        headers={"Content-Type": "application/vnd.schemaregistry.v1+json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            print(f"kaydedildi: {SUBJECT} -> {r.read().decode()}")
    except urllib.error.HTTPError as e:
        sys.exit(f"hata {e.code}: {e.read().decode()}")


if __name__ == "__main__":
    main()
