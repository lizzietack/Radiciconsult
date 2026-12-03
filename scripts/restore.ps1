# Restore a backup made by backup.ps1 / backup.sh (Windows).
# Usage: powershell -ExecutionPolicy Bypass -File scripts\restore.ps1 backups\hq_YYYYMMDDTHHMMSSZ.dump
param([Parameter(Mandatory = $true)][string]$Dump)
# "Continue": docker writes progress to stderr, which Windows PowerShell 5.1 would otherwise treat as fatal.
$ErrorActionPreference = "Continue"
Set-Location (Join-Path $PSScriptRoot "..")
if (-not (Test-Path $Dump)) { Write-Host "no such file: $Dump" -ForegroundColor Red; exit 1 }
$ok = Read-Host "This REPLACES the current database with $Dump. Type 'restore' to continue"
if ($ok -ne "restore") { exit 1 }
$apps = @("backend", "agent-orchestrator", "market-data-worker", "news-worker", "paper-trading-worker", "scheduler", "frontend")
docker compose stop @apps
if ($LASTEXITCODE -ne 0) { Write-Host "could not stop services (is Docker running?)" -ForegroundColor Red; exit 1 }
$name = Split-Path $Dump -Leaf

# The restore commands go into a script file in .\backups (mounted at /backups in the postgres container)
# rather than a command-line argument: Windows PowerShell 5.1 mangles embedded double quotes in arguments
# to native programs. Written with LF endings so sh can run it.
# TimescaleDB requires pre/post restore hooks around pg_restore.
$script = @'
set -eu
psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d postgres -c "DROP DATABASE IF EXISTS \"$POSTGRES_DB\" WITH (FORCE)"
psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d postgres -c "CREATE DATABASE \"$POSTGRES_DB\""
psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "CREATE EXTENSION IF NOT EXISTS timescaledb" -c "SELECT timescaledb_pre_restore()"
pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner "$DUMP"
psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT timescaledb_post_restore()"
'@
$scriptPath = Join-Path (Get-Location) "backups\.restore.sh"
[System.IO.File]::WriteAllText($scriptPath, ($script -replace "`r`n", "`n"), (New-Object System.Text.UTF8Encoding($false)))
docker compose exec -T -e DUMP=/backups/$name postgres sh /backups/.restore.sh
$rc = $LASTEXITCODE
Remove-Item $scriptPath -Force -ErrorAction SilentlyContinue
docker compose start @apps
if ($rc -ne 0) { Write-Host "Restore FAILED (exit $rc) - see messages above." -ForegroundColor Red; exit 1 }
Write-Host "Restore complete."
