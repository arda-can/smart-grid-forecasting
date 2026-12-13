# Smart Grid Forecasting

Gerçek zamanlı akıllı şebeke tahmin ve anomali platformu. Akıllı sayaç okumalarını akış olarak alır, zaman serisi veritabanında saklar, hane bazında ve şebeke toplamında 24 saat sonrası için olasılıksal tahmin üretir, anomalileri tespit edip Telegram'a uyarı gönderir.

> **Durum:** Aşama 0 (altyapı) ve Aşama 1 (sayaç simülatörü) tamamlandı. Yol haritası aşağıda.

## Mimari

```
[Sayaç Simülatörü] ──► Redpanda (meter.readings) ──► [Ingest Consumer] ──► TimescaleDB (ham)
   │ anomali enjeksiyonu       │                                                │
   └─► anomaly_labels (DB)     └──► [Anomali Consumer] ──► Telegram             ▼
                                                                   Continuous aggregates (15 dk / 1 sa)
                                                                                │
                                                                       dbt (öznitelikler)
                                                                                │
                 Prefect ──► eğitim / backtest / saatlik tahmin ──► MLflow (model kayıt defteri)
                                                                                │
                                                FastAPI /forecast ◄─────────────┤
                                                                                ▼
                                                     Grafana (tüketim, tahmin, hata, sistem sağlığı)
```

## Tek komutla çalıştır

Gereksinimler: Docker (Compose v2) ve [uv](https://docs.astral.sh/uv/).

```bash
cp .env.example .env
make up                    # Windows: .\tasks.ps1 up
make schema                # mesaj şemasını Schema Registry'ye kaydet
make simulate-synthetic    # veri indirmeden duman testi (200 hane)
make rate                  # topic'teki msg/s değerini ölç
```

| Servis | Adres |
|---|---|
| Redpanda (Kafka API) | `localhost:19092` |
| Schema Registry | http://localhost:18081 |
| TimescaleDB | `localhost:5434` (grid/grid) |
| Prefect UI | http://localhost:4200 |
| MLflow | http://localhost:5000 |
| Grafana | http://localhost:3000 (admin/admin) |
| API | http://localhost:8000/docs |

### Gerçek veri (London Smart Meters)

Kaggle'daki "Smart meters in London" setinden `halfhourly_dataset/block_*.csv` dosyalarını `data/raw/` altına koy:

```bash
make prepare RAW="data/raw/block_0.csv data/raw/block_1.csv"   # -> data/processed/london_subset.parquet
make simulate
```

`prepare` adımı bir rapor (`*.report.json`) üretir. Raporda kapsama, aykırı değerler, yaz saati teşhisi ve **veri sağlık kontrolü** bulunur.

## Sayaç simülatörü

- **Hızlandırılmış zaman:** varsayılan olarak 1 gerçek saniye = 30 simüle dakika (`--speed 1800`). 200 hane için bu, saniyede yaklaşık 200 mesaj demek.
- **Mesaj:** `{schema_version, event_id, meter_id, ts, kwh, voltage, sent_at}`. Şema dosyası [simulator/schemas/meter_reading.v1.json](simulator/schemas/meter_reading.v1.json). Kafka anahtarı `meter_id` olduğu için her sayacın mesajları aynı bölümde ve sırayla kalır.
- **Voltaj sentetiktir:** London verisinde voltaj yok. 230 V + sayaca özgü sapma + gürültü − yüke bağlı düşüm olarak üretilir.
- **Anomali enjeksiyonu:** her anomali, gerçek etiketiyle `anomaly_labels` tablosuna yazılır. Bu etiketler akışa girmez; tespit katmanının precision/recall değerini ölçmek için kullanılır.

  | Tür | Davranış |
  |---|---|
  | `zero` | 3-24 saat boyunca 0 kWh (arıza) |
  | `spike` | 1-2 okuma boyunca ×5-10 |
  | `freeze` | 4-24 saat boyunca aynı değerin tekrarı (sayaç donması) |
  | `negative` | Tek okumada negatif değer (sensör hatası) |
  | `night_theft` | 2-5 gece boyunca 00:00-06:00 UTC arası sabit ek yük (kaçak) |
- **Gerçekçilik:** okumaların %1'i aynı `event_id` ile tekrar gönderilir, %0,5'i 30 dakika ile 6 saat arası gecikmeyle gelir, %0,1'i şemaya uymaz (DLQ testi için).

## Tasarım kararları

- **Redpanda, Kafka yerine:** Kafka API'siyle uyumlu, tek konteynerde çalışır ve ZooKeeper/KRaft kurulumu gerektirmez. İstemci kodu (`confluent-kafka`) Kafka ile birebir aynı.
- **TimescaleDB:** PostgreSQL üzerinde hypertable, sıkıştırma ve continuous aggregate özellikleri hazır gelir.
- **Prefect, Airflow yerine:** tek kişilik bir projede Airflow'un kurulum ve işletme yükü gereksiz. Prefect flow'ları saf Python ile yazılır.
- **Teslim garantisi:** sistem *at-least-once* teslim + idempotent yazım (`PRIMARY KEY (meter_id, ts)`, `ON CONFLICT DO NOTHING`) üzerine kurulu. "Exactly-once" iddiası yok.
- **Zaman:** her şey UTC'de saklanır. Yerel saate yalnızca gösterimde dönüştürülür.
- **Veri sağlık kapısı:** otokorelasyonu ve günlük profili olmayan seriler uyarı üretir. Bu kontrolün neden var olduğu [docs/00_mevcut_analiz_raporu.md](docs/00_mevcut_analiz_raporu.md) içinde anlatılıyor.
- **Lint:** `ruff` (lint + black uyumlu format), pre-commit üzerinden.

## Yol haritası

- [x] 0. Altyapı iskeleti
- [x] 1. Veri hazırlama ve sayaç simülatörü
- [ ] 2. Consumer, DLQ, hypertable politikaları, continuous aggregate'ler
- [ ] 3. dbt öznitelik katmanı
- [ ] 4. Modeller ve rolling-origin backtest (seasonal naive, LightGBM, N-BEATS, quantile) ile hava deneyi (Diebold-Mariano)
- [ ] 5. Prefect + MLflow (champion/challenger) + FastAPI
- [ ] 6. Katmanlı anomali tespiti ve Telegram
- [ ] 7. Grafana panoları
- [ ] 8. CI, testler, sunum

## Geliştirme

```bash
uv sync --group dev
uv run python -m pytest
uv run python -m ruff check . && uv run python -m ruff format --check .
```

## Bilinen sınırlamalar

- Voltaj sentetiktir (bkz. yukarı).
- Simülatör geçmiş zaman damgalarını korur. "Canlı" panolardaki tazelik ölçümü bu yüzden `ingested_at` sütununa göre yapılır.
