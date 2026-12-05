"""Alert scanning (runs on the paper worker: database only, no API calls)."""

from app.alerts import service
from app.db.session import session_scope
from app.workers.celery_app import celery_app


@celery_app.task(name="hq.alerts.scan")
def scan(symbol: str = "XAUUSD") -> dict:
    """Run the enabled alert rules over stored data and store any new alerts."""
    with session_scope() as db:
        return service.scan(db, symbol)


@celery_app.task(name="hq.alerts.scan_markets")
def scan_markets() -> dict:
    """The market-specific alert rules for each switched-on market besides gold (news and the calendar are scanned once, with gold)."""
    from app.data import markets

    out = {}
    with session_scope() as db:
        syms = markets.extra(db)
    for sym in syms:
        try:
            with session_scope() as db:
                out[sym] = service.scan(db, sym, only=service.MARKET_RULES)
        except Exception as e:  # noqa: BLE001 - one market's problem must not stop the others
            out[sym] = {"error": f"{type(e).__name__}: {e}"[:300]}
    return out
