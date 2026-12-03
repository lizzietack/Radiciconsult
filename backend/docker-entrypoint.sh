#!/bin/sh
# Single image, multiple roles. Usage: docker-entrypoint.sh <api|worker QUEUE CONCURRENCY|beat|migrate>
set -eu
role="${1:-api}"
case "$role" in
  migrate)
    exec alembic upgrade head ;;
  api)
    alembic upgrade head
    exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers ;;
  worker)
    queue="$2"; conc="${3:-1}"
    exec celery -A app.workers.celery_app worker -Q "$queue" -n "${queue}@%h" \
      --concurrency "$conc" --loglevel "${LOG_LEVEL:-INFO}" --without-gossip --without-mingle ;;
  beat)
    exec celery -A app.workers.celery_app beat --loglevel "${LOG_LEVEL:-INFO}" \
      --schedule /tmp/celerybeat-schedule ;;
  *) exec "$@" ;;
esac
