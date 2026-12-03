# Logical backup of the PostgreSQL database to .\backups (Windows).
# "Continue": docker writes progress to stderr, which Windows PowerShell 5.1 would otherwise treat as fatal.
$ErrorActionPreference = "Continue"
Set-Location (Join-Path $PSScriptRoot "..")
New-Item -ItemType Directory -Force -Path "backups" | Out-Null
$ts = (Get-Date).ToUniversalTime().ToString("yyyyMMddTHHmmssZ")
# Single-quoted so $POSTGRES_* expand inside the container, and no embedded double quotes
# (Windows PowerShell 5.1 mangles those in arguments to native programs).
$cmd = 'pg_dump -U $POSTGRES_USER -d $POSTGRES_DB -Fc -f /backups/hq_' + $ts + '.dump'
docker compose exec -T postgres sh -c $cmd
if ($LASTEXITCODE -ne 0) { Write-Host "pg_dump failed (is the stack running?)" -ForegroundColor Red; exit 1 }
Write-Host "Backup written to .\backups\hq_$ts.dump"
Get-ChildItem "backups\hq_*.dump" | Sort-Object LastWriteTime -Descending | Select-Object -Skip 14 | Remove-Item
