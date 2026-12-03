# Logical backup of the PostgreSQL database to .\backups (Windows).
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
New-Item -ItemType Directory -Force -Path "backups" | Out-Null
$ts = (Get-Date).ToUniversalTime().ToString("yyyyMMddTHHmmssZ")
$file = "/backups/hq_$ts.dump"
docker compose exec -T postgres sh -c "pg_dump -U `"`$POSTGRES_USER`" -d `"`$POSTGRES_DB`" -Fc -f $file"
if ($LASTEXITCODE -ne 0) { throw "pg_dump failed" }
Write-Host "Backup written to .\backups\hq_$ts.dump"
Get-ChildItem "backups\hq_*.dump" | Sort-Object LastWriteTime -Descending | Select-Object -Skip 14 | Remove-Item
