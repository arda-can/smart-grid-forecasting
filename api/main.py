"""FastAPI servisi. Aşama 0: sadece sağlık uçları. /forecast ve /model-info Aşama 5'te eklenecek."""

from __future__ import annotations

import os

import psycopg
from fastapi import FastAPI

app = FastAPI(title="Smart Grid Forecasting API", version="0.1.0")
DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://grid:grid@localhost:5434/grid")


@app.get("/health")
def health() -> dict:
    """Konteyner sağlık kontrolü: süreç ayakta mı? (DB'ye bağımlı değil, bkz. /health/db)"""
    return {"status": "ok"}


@app.get("/health/db")
def health_db() -> dict:
    try:
        with psycopg.connect(DATABASE_URL, connect_timeout=3) as conn:
            conn.execute("SELECT 1")
        return {"status": "ok", "db": "ok"}
    except psycopg.Error as e:
        return {"status": "degraded", "db": str(e).splitlines()[0]}
