# Restore a backup made by backup.ps1 / backup.sh (Windows).
# Usage: powershell -ExecutionPolicy Bypass -File scripts\restore.ps1 backups\hq_YYYYMMDDTHHMMSSZ.dump
param([Parameter(Mandatory = $true)][string]$Dump)
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
if (-not (Test-Path $Dump)) { throw "no such file: $Dump" }
$ok = Read-Host "This REPLACES the current database with $Dump. Type 'restore' to continue"
if ($ok -ne "restore") { exit 1 }
$apps = @("backend", "agent-orchestrator", "market-data-worker", "news-worker", "paper-trading-worker", "scheduler", "frontend")
docker compose stop @apps
$name = Split-Path $Dump -Leaf
# TimescaleDB requires pre/post restore hooks around pg_restore.
$script = @'
psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d postgres -c "DROP DATABASE IF EXISTS \"$POSTGRES_DB\" WITH (FORCE)"
psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d postgres -c "CREATE DATABASE \"$POSTGRES_DB\""
psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "CREATE EXTENSION IF NOT EXISTS timescaledb" -c "SELECT timescaledb_pre_restore()"
pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner "$DUMP"
psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT timescaledb_post_restore()"
'@
$script = $script -replace "`r`n", "`n"
docker compose exec -T -e DUMP="/backups/$name" postgres sh -euc $script
docker compose start @apps
Write-Host "Restore complete."
