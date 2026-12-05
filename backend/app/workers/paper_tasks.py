"""Paper trading tasks (paper queue)."""

from app.db.session import session_scope
from app.paper import service
from app.workers.celery_app import celery_app


@celery_app.task(name="hq.paper.tick")
def tick(symbol: str = "XAUUSD") -> dict:
    """Act on new approved decisions, fill pending simulated orders, and manage the open position."""
    with session_scope() as db:
        return service.tick(db, symbol)


@celery_app.task(name="hq.paper.tick_markets")
def tick_markets() -> dict:
    """The paper tick for each switched-on market besides gold."""
    from app.data import markets

    out = {}
    with session_scope() as db:
        syms = markets.extra(db)
    for sym in syms:
        try:
            with session_scope() as db:
                out[sym] = service.tick(db, sym)
        except Exception as e:  # noqa: BLE001 - one market's problem must not stop the others
            out[sym] = {"error": f"{type(e).__name__}: {e}"[:300]}
    return out
