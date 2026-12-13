# Windows PowerShell karşılığı: Makefile ile aynı hedefler.
#   .\tasks.ps1 up
#   .\tasks.ps1 simulate-synthetic
#   .\tasks.ps1 prepare data\raw\block_0.csv data\raw\block_1.csv
param(
    [Parameter(Position = 0)][string]$Target = "help",
    [Parameter(Position = 1, ValueFromRemainingArguments = $true)][string[]]$Rest
)
$ErrorActionPreference = "Stop"
$Db = "postgresql://grid:grid@localhost:5434/grid"

switch ($Target) {
    "up"                 { docker compose up -d --build --wait; docker compose ps }
    "down"               { docker compose --profile stream down }
    "reset"              { docker compose --profile stream down -v }
    "ps"                 { docker compose ps }
    "logs"               { docker compose logs -f --tail=100 }
    "topics"             { docker compose exec redpanda rpk topic describe meter.readings -p }
    "schema"             { uv run python scripts/register_schema.py }
    "prepare"            { uv run python scripts/prepare_london.py @Rest }
    "simulate"           { uv run python -m simulator --db $Db @Rest }
    "simulate-synthetic" { uv run python -m simulator --synthetic --n-meters 200 --db $Db @Rest }
    "simulate-docker"    { docker compose --profile stream up -d --build simulator }
    "rate"               { uv run python scripts/topic_rate.py --seconds 10 }
    "test"               { uv run python -m pytest @Rest }
    "lint"               { uv run python -m ruff check .; uv run python -m ruff format --check . }
    "fmt"                { uv run python -m ruff check --fix .; uv run python -m ruff format . }
    default {
        "Hedefler: up down reset ps logs topics schema prepare simulate simulate-synthetic simulate-docker rate test lint fmt"
    }
}
