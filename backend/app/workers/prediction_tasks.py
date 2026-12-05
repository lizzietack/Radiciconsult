"""Prediction scoring (runs on the paper worker: database only, no API calls)."""

from app.db.session import session_scope
from app.predictions import service
from app.workers.celery_app import celery_app


@celery_app.task(name="hq.predictions.score")
def score(symbol: str = "XAUUSD") -> dict:
    """Check every judgement whose horizon has ended against the stored price."""
    with session_scope() as db:
        return service.score_due(db, symbol)


@celery_app.task(name="hq.predictions.score_markets")
def score_markets() -> dict:
    """Prediction checks for each switched-on market besides gold."""
    from app.data import markets

    out = {}
    with session_scope() as db:
        syms = markets.extra(db)
    for sym in syms:
        try:
            with session_scope() as db:
                out[sym] = service.score_due(db, sym)
        except Exception as e:  # noqa: BLE001 - one market's problem must not stop the others
            out[sym] = {"error": f"{type(e).__name__}: {e}"[:300]}
    return out
