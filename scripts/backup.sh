#!/usr/bin/env bash
# Logical backup of the PostgreSQL database to ./backups (custom format, compressed).
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p backups
ts=$(date -u +%Y%m%dT%H%M%SZ)
file="/backups/hq_${ts}.dump"
docker compose exec -T postgres sh -c "pg_dump -U \"\$POSTGRES_USER\" -d \"\$POSTGRES_DB\" -Fc -f $file"
echo "Backup written to ./backups/hq_${ts}.dump"
# Keep the newest 14 backups
ls -1t backups/hq_*.dump 2>/dev/null | tail -n +15 | xargs -r rm --
