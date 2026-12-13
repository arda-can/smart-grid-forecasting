-- 001_init.sql — temel şema (Aşama 0-1)
-- Aşama 2'de: sıkıştırma, retention ve continuous aggregate'ler 002_*.sql olarak eklenecek.
-- Her şey UTC'de saklanır (timestamptz). Gösterimde dönüştür.

CREATE EXTENSION IF NOT EXISTS timescaledb;

-- Ham sayaç okumaları (consumer yazar, Aşama 2)
CREATE TABLE IF NOT EXISTS readings (
    meter_id     TEXT             NOT NULL,
    ts           TIMESTAMPTZ      NOT NULL,
    kwh          DOUBLE PRECISION,
    voltage      DOUBLE PRECISION,
    event_id     UUID             NOT NULL,
    ingested_at  TIMESTAMPTZ      NOT NULL DEFAULT now(),
    PRIMARY KEY (meter_id, ts)          -- idempotent yazım: ON CONFLICT (meter_id, ts) DO NOTHING
);
SELECT create_hypertable('readings', by_range('ts', INTERVAL '7 days'), if_not_exists => TRUE);

-- Simülatörün enjekte ettiği anomalilerin gerçek etiketleri (ground truth).
-- Akışa GİRMEZ: tespit katmanı bu tabloyu göremez, sadece değerlendirmede kullanılır (Aşama 6).
CREATE TABLE IF NOT EXISTS anomaly_labels (
    anomaly_id    UUID         PRIMARY KEY,
    meter_id      TEXT         NOT NULL,
    anomaly_type  TEXT         NOT NULL CHECK (anomaly_type IN
                   ('zero', 'spike', 'night_theft', 'freeze', 'negative')),
    start_ts      TIMESTAMPTZ  NOT NULL,   -- simüle zaman, ilk etkilenen okuma
    end_ts        TIMESTAMPTZ  NOT NULL,   -- simüle zaman, son etkilenen okuma (dahil)
    n_readings    INTEGER      NOT NULL,
    params        JSONB        NOT NULL DEFAULT '{}'::jsonb,
    run_id        TEXT         NOT NULL,   -- hangi simülasyon koşusu
    created_at    TIMESTAMPTZ  NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS anomaly_labels_meter_ts ON anomaly_labels (meter_id, start_ts);
