"""Alert scanning (runs on the paper worker: database only, no API calls)."""

from app.alerts import service
from app.db.session import session_scope
from app.workers.celery_app import celery_app


@celery_app.task(name="hq.alerts.scan")
def scan(symbol: str = "XAUUSD") -> dict:
    """Run the enabled alert rules over stored data and store any new alerts."""
    with session_scope() as db:
        return service.scan(db, symbol)
