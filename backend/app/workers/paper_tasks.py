"""Paper trading tasks (paper queue)."""

from app.db.session import session_scope
from app.paper import service
from app.workers.celery_app import celery_app


@celery_app.task(name="hq.paper.tick")
def tick(symbol: str = "XAUUSD") -> dict:
    """Act on new approved decisions, fill pending simulated orders, and manage the open position."""
    with session_scope() as db:
        return service.tick(db, symbol)
