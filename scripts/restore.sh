#!/usr/bin/env bash
# Restore a backup made by backup.sh. Stops app services, restores, restarts.
# Usage: scripts/restore.sh backups/hq_YYYYMMDDTHHMMSSZ.dump
set -euo pipefail
cd "$(dirname "$0")/.."
dump="${1:?usage: restore.sh backups/<file>.dump}"
[[ -f "$dump" ]] || { echo "no such file: $dump"; exit 1; }
read -r -p "This REPLACES the current database with $dump. Type 'restore' to continue: " ok
[[ "$ok" == "restore" ]] || exit 1
apps="backend agent-orchestrator market-data-worker news-worker paper-trading-worker scheduler frontend"
docker compose stop $apps
# TimescaleDB requires pre/post restore hooks around pg_restore.
docker compose exec -T -e DUMP="/backups/$(basename "$dump")" postgres sh -euc '
  psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d postgres -c "DROP DATABASE IF EXISTS \"$POSTGRES_DB\" WITH (FORCE)"
  psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d postgres -c "CREATE DATABASE \"$POSTGRES_DB\""
  psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "CREATE EXTENSION IF NOT EXISTS timescaledb" -c "SELECT timescaledb_pre_restore()"
  pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner "$DUMP"
  psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT timescaledb_post_restore()"
'
docker compose start $apps
echo "Restore complete."
