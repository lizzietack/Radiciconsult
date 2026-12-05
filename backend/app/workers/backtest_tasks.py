"""Backtests (paper worker: database only, no API or model calls)."""

from celery.exceptions import SoftTimeLimitExceeded

from app.backtest import service
from app.db.session import session_scope
from app.workers.celery_app import celery_app


@celery_app.task(name="hq.backtest.run", soft_time_limit=600, time_limit=660, acks_late=False)
def run(run_id: str) -> dict:
    try:
        with session_scope() as db:
            return service.execute(db, run_id)
    except SoftTimeLimitExceeded:
        with session_scope() as db:
            service.fail(db, run_id, "stopped after 10 minutes: choose a shorter period")
        raise
    except Exception as e:
        with session_scope() as db:
            service.fail(db, run_id, f"failed: {type(e).__name__}")
        raise
