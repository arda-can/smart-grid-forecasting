# Mevcut Analizlerin Değerlendirmesi ve Projeye Etkisi

*Tarih: 21 Kasım 2026 · Kapsam: Smart Grid Forecasting projesine başlamadan önce eldeki çalışmaların gözden geçirilmesi*

## 1. Özet

- Akıllı şebeke projesinin çıkış noktası olan "**stajda bulduğum sınırlı hava etkisi**" bulgusu `GitHUB/Veri seti/Data.ipynb` içindeki analizden geliyor.
- O analizin istatistikleri doğru hesaplanmış, ama **kullanılan veri seti sentetik**: her sütun birbirinden bağımsız, düzgün dağılımlı rastgele sayılarla üretilmiş. Bu yüzden hava ile tüketim arasında ilişki çıkmaması bir enerji bulgusu değil, veri üretecinin bir özelliği.
- Bu durum projeyi zayıflatmıyor, tersine **daha güçlü bir hikâye** veriyor: *"Staj verisinde hava etkisi bulamadım. Nedenini araştırınca verinin sentetik olduğunu gösterdim. Hipotezi gerçek veride (London + Open-Meteo, EPİAŞ) ve tahmin performansı üzerinden Diebold-Mariano testiyle yeniden sınadım."*
- Plandaki tek değişiklik: hava deneyi gerçek veride yapılacak, boru hattına da bir **veri sağlık kapısı** eklenecek (bu ilk sürümde eklendi, bkz. §5).

## 2. İncelenen çalışmalar

| Çalışma | Konum | Bu projeyle ilişkisi |
|---|---|---|
| IIoT Smart Grid enerji analizi | `Kod/GitHUB/Veri seti/Data.ipynb` (146 hücre) | **Doğrudan.** Hava–tüketim hipotezinin kaynağı |
| Akıllı BİSİM (staj projesi) | `Kod/Staj_Projesi/akilli-bisim-sistemi` | **Beceri aktarımı.** FastAPI, LightGBM, Open-Meteo, `holidays`, Alembic, pytest, Docker Compose |
| Adult Income: ExtraTrees ve RandomForest | `Kod/GitHUB/Adult Income Dataset` | **Dolaylı.** Olasılık kalibrasyonu (Brier, ROC/PR AUC) → P10/P90 aralıklarının kalibrasyonu (kapsama oranı) |

## 3. Data.ipynb'deki bulgular (olduğu gibi)

Veri: `iiot_smart_grid_dataset.csv`, 8.737 saatlik satır, 20 sütun, 2023-01-01 → 2023-12-31, eksik değer yok.

| Analiz | Sonuç |
|---|---|
| Sıcaklık ile tüketim arasındaki Pearson korelasyonu | r = −0,0009 |
| Sıcaklık aralıklarına göre ortalama tüketim (0-10 / 10-20 / 20-30 / 30-40 °C) | 2,727 / 2,712 / 2,740 / 2,716 kWh (fark yok) |
| Güneşli ve bulutlu saatlerde tüketim, t-testi | t = −1,89, p = 0,059 → anlamlı değil |
| Hava durumu ile verimlilik seviyesi, ki-kare | χ² = 10,42, sd = 6, p = 0,108 → bağımsız |
| Tüketimin normalliği (Shapiro-Wilk, Anderson-Darling) | Normal değil |
| Diğer korelasyon matrisleri (voltaj, akım, güç faktörü, frekans) | Tüm \|r\| < 0,03 |

## 4. Kritik bulgu: veri sentetik

Bu, notebook'ta olmayan ve benim eklediğim bir kontrol. Gerçek bir sayaç ya da hava istasyonu verisinde olması gereken yapıları aradım:

| Kontrol | Gerçek veride beklenen | Bu veri setinde |
|---|---|---|
| Tüketimin 1 saat gecikmeli otokorelasyonu | Belirgin pozitif (tipik olarak 0,5'in üstü) | **−0,015** |
| Tüketimin 24 saat gecikmeli otokorelasyonu (günlük döngü) | Pozitif | **0,0007** |
| Tüketimin 168 saat gecikmeli otokorelasyonu (haftalık döngü) | Pozitif | **−0,008** |
| Sıcaklığın 1 saat gecikmeli otokorelasyonu | ~0,95'in üstü (sıcaklık yavaş değişir) | **−0,001** (ardışık saatler: 21 → 7 → 26 °C) |
| Aylık ortalama sıcaklık | Belirgin mevsimsellik | Ocak 16,7 °C, Temmuz 17,3 °C (mevsim yok) |
| Saate göre ortalama tüketim (ANOVA) | Sabah ve akşam tepeleri | p = 0,13 (gün içi örüntü yok) |
| Tüketim dağılımı | Sağa çarpık, sıfıra yakın yığılma | U(0,5; 5,0) ile uyumlu (KS p = 0,14) |
| Sıcaklık dağılımı | Mevsime göre çok tepeli | U(−5; 40) ile uyumlu (KS p = 0,71) |
| `Previous_Day_Consumption_kWh` ile gerçek 24 saat önceki değer | r ≈ 1 | **r = −0,011** (sütun anlamsız) |
| `V × I × PF / 1000` ile `Active_Power_kW` | r ≈ 1 (fizik kuralı) | **r = −0,027** |

**Sonuç:** Her sütun bağımsız rastgele çekilmiş. Bu veride hava ile tüketim arasında ilişki bulunamaz, çünkü üretimde böyle bir ilişki kurulmamış. Analizin tekniği doğru, ama ondan çıkan "sınırlı hava etkisi" cümlesi gerçek dünyaya genellenemez.

Notebook portföyde kalacaksa düzeltilmesi iyi olacak küçük noktalar:

- **Hücre 66** `corr` değişkenini yazdırıyor ama değişken o satırdan **sonra** hesaplanıyor. Bu yüzden ekrana önceki hücredeki sıcaklık korelasyonu çıkıyor.
- Shapiro testi normalliği reddettiği hâlde güneşli/bulutlu karşılaştırmasında t-testi kullanılmış. n büyük olduğu için sonuç pek değişmez, ama Mann-Whitney U ya da Welch t-testi daha tutarlı olur.
- Notebook'un başına "Bu veri sentetiktir; kanıtı şu tablo" diye bir bölüm eklemek, eleştirel düşünmeyi gösteren güçlü bir portföy detayı olur.

## 5. Plana etkisi: ne değişiyor?

| Plan maddesi | Değişiklik |
|---|---|
| Aşama 1, veri seçimi | London Smart Meters ana kaynak olarak kalıyor. `scripts/prepare_london.py` temizliği yapıyor ve **veri sağlık raporu** üretiyor (otokorelasyon, günlük profil). Rapor sağlık kontrolünü geçemezse uyarı veriyor. |
| Aşama 1, voltaj | London verisinde voltaj yok. Simülatör voltajı sentezliyor: 230 V + sayaca özgü sapma + gürültü − yüke bağlı düşüm. README'de açıkça yazılı. |
| Aşama 3, dbt | `fct_features_hourly` üzerine bir sağlık testi ekle: hane bazında 24 saat gecikmeli otokorelasyon belirli bir eşiğin altındaysa uyarı ver. Staj dersi böylece koda dönüşmüş olur. |
| Aşama 4, hava deneyi | Deney **gerçek veride** yapılacak. London için Open-Meteo'dan 51,51 K, −0,13 B koordinatlarının saatlik geçmiş verisi kullanılacak. Hipotezi yeniden yaz: *"Hava öznitelikleri, takvim ve gecikme özniteliklerine ek olarak 24 saatlik tahmin hatasını anlamlı ölçüde azaltır mı?"* |
| Aşama 4, ikinci veri | EPİAŞ (Türkiye saatlik toplam tüketim) ile aynı deneyi tekrarla. Londra'da evlerin çoğu gazla ısındığı için elektrikte hava etkisi sınırlı **çıkabilir**. Türkiye'de yaz klima yükü daha güçlü bir etki **gösterebilir**. Bu iki tahmin henüz sınanmadı; sonuç ne çıkarsa çıksın, iki ülkeyi karşılaştırmak hikâyeye derinlik katar. |
| Mülakat hikâyesi | "Doğruladım/çürüttüm" yerine: *"Staj verisinin sentetik olduğunu tespit ettim. Bu yüzden boru hattına veri sağlık kontrolü koydum ve hipotezi iki gerçek veri setinde sınadım."* |

**BİSİM projesinden yeniden kullanılabilecekler:** Open-Meteo istemcisi ve `holidays` ile takvim öznitelikleri (Aşama 3), LightGBM öznitelik mühendisliği kalıpları (Aşama 4), FastAPI klasör yapısı ve pytest düzeni (Aşama 5 ve 8).

## 6. Bu oturumda yapılanlar (Aşama 0 ve 1)

- `docker-compose.yml` yazıldı. 6 çekirdek servis var: redpanda, timescaledb, prefect, mlflow, grafana, api. Her birinin healthcheck'i tanımlı. Ayrıca topic'leri oluşturan tek seferlik bir `redpanda-init` servisi var.
- `db/migrations/001_init.sql`: `readings` hypertable'ı (PK `(meter_id, ts)`, Aşama 2'deki idempotent yazım için hazır) ve `anomaly_labels` tablosu (gerçek etiketler).
- `simulator/` yazıldı:
  - Hızlandırılmış oynatma: 1 gerçek saniye = 30 simüle dakika.
  - JSON Schema ve Schema Registry kaydı.
  - 5 anomali türü: zero, spike, freeze, negative, night_theft. Her biri etiketlenip ayrı tabloya yazılıyor.
  - Gerçekçilik için geç gelen, tekrarlanan ve bozuk mesajlar. Bozuk mesajlar Aşama 2'de DLQ testine kaynak olacak.
- `scripts/prepare_london.py` (temizlik + sağlık raporu + yaz saati teşhisi), `register_schema.py`, `topic_rate.py`.
- 25 birim testi, hepsi geçiyor. Lint (ruff) temiz. CI iş akışı tanımlı.
- Dry-run ölçümü: Kafka olmadan 200 hane × 7 gün = 67.880 mesaj 1,6 saniyede üretildi. Simülatör darboğaz değil.

**Henüz doğrulanmadı:** Bu makinede Docker kurulu olmadığı için `docker compose up` çalıştırılamadı. Aşama 0'ın "6 servis healthy" kriteri Docker Desktop kurulduktan sonra sınanacak.

## 7. Sıradaki adımlar

1. **Docker Desktop'ı kur** (WSL2 arka ucuyla). Ardından `.\tasks.ps1 up` ile 6 servisin `healthy` olduğunu doğrula.
2. **London verisini indir.** Kaggle'daki "Smart meters in London" setinden 2-4 adet `halfhourly_dataset/block_*.csv` dosyası yeterli. `data/raw/` altına koy ve şunu çalıştır: `.\tasks.ps1 prepare data\raw\block_0.csv data\raw\block_1.csv`
   - Raporda `dst_diagnostics` alanına bak. Ekim ayında çift kayıt varsa zaman damgaları yerel saattir; o zaman `--source-tz Europe/London` ekle.
3. `.\tasks.ps1 schema`, ardından `.\tasks.ps1 simulate`, ardından ayrı bir terminalde `.\tasks.ps1 rate`. Ekranda saniyede yüzlerce mesaj görülürse **Aşama 1 tamamdır**.
4. Aşama 2: consumer (toplu insert, `ON CONFLICT DO NOTHING`, DLQ) ve "çöküp kaldığı yerden devam etme" testi.
