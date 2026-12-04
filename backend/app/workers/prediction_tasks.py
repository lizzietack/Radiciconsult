"""Prediction scoring (runs on the paper worker: database only, no API calls)."""

from app.db.session import session_scope
from app.predictions import service
from app.workers.celery_app import celery_app


@celery_app.task(name="hq.predictions.score")
def score(symbol: str = "XAUUSD") -> dict:
    """Check every judgement whose horizon has ended against the stored price."""
    with session_scope() as db:
        return service.score_due(db, symbol)
