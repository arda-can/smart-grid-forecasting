# Linux / macOS / WSL / CI. Windows PowerShell için: .\tasks.ps1 <hedef>
.PHONY: help up down ps logs reset topics schema simulate simulate-synthetic simulate-docker rate prepare test lint fmt

COMPOSE := docker compose
RAW ?= data/raw/*.csv

help:  ## Hedefleri listele
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk -F':.*?## ' '{printf "  %-20s %s\n", $$1, $$2}'

up:  ## Çekirdek 6 servisi başlat ve hepsi healthy olana kadar bekle
	$(COMPOSE) up -d --build --wait
	$(COMPOSE) ps

down:  ## Servisleri durdur (veriler kalır)
	$(COMPOSE) --profile stream down

reset:  ## Servisleri durdur ve TÜM verileri sil
	$(COMPOSE) --profile stream down -v

ps:
	$(COMPOSE) ps

logs:
	$(COMPOSE) logs -f --tail=100

topics:  ## Topic'leri ve bölümlerini göster
	$(COMPOSE) exec redpanda rpk topic describe meter.readings -p

schema:  ## Mesaj şemasını Schema Registry'ye kaydet
	uv run python scripts/register_schema.py

prepare:  ## London verisinden alt küme üret (RAW=data/raw/block_0.csv)
	uv run python scripts/prepare_london.py $(RAW)

simulate:  ## Gerçek veriyi yerelden Redpanda'ya oynat
	uv run python -m simulator --db postgresql://grid:grid@localhost:5434/grid

simulate-synthetic:  ## Veri indirmeden duman testi (200 sentetik hane)
	uv run python -m simulator --synthetic --n-meters 200 --db postgresql://grid:grid@localhost:5434/grid

simulate-docker:  ## Simülatörü konteynerde çalıştır
	$(COMPOSE) --profile stream up -d --build simulator

rate:  ## meter.readings topic'indeki mesaj hızını ölç
	uv run python scripts/topic_rate.py --seconds 10

test:  ## Birim testleri
	uv run python -m pytest

lint:  ## ruff lint + format kontrolü
	uv run python -m ruff check .
	uv run python -m ruff format --check .

fmt:
	uv run python -m ruff check --fix .
	uv run python -m ruff format .
