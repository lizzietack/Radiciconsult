"""Alert scanning (runs on the paper worker: database only, no API calls)."""

from contextlib import contextmanager

import redis

from app.alerts import service
from app.core.config import get_settings
from app.db.session import session_scope
from app.workers.celery_app import celery_app

LOCK = "hq:lock:alerts-scan"


@contextmanager
def one_scan_at_a_time():
    """The gold scan and the other markets' scan share stored state (structure trends, Telegram sends), so
    they never run at once. A scan that cannot get the lock within 50 s is skipped; the next one (a minute
    later) catches up, since rules look back over stored data."""
    lock = redis.Redis.from_url(get_settings().redis_url).lock(LOCK, timeout=240, blocking_timeout=50)
    got = lock.acquire()
    try:
        yield got
    finally:
        if got:
            try:
                lock.release()
            except redis.exceptions.LockError:
                pass  # expired after 240 s: another scan may already hold it


@celery_app.task(name="hq.alerts.scan")
def scan(symbol: str = "XAUUSD") -> dict:
    """Run the enabled alert rules over stored data and store any new alerts."""
    with one_scan_at_a_time() as got:
        if not got:
            return {"skipped": "another alert scan is running"}
        with session_scope() as db:
            return service.scan(db, symbol)


@celery_app.task(name="hq.alerts.scan_markets")
def scan_markets() -> dict:
    """The market-specific alert rules for each switched-on market besides gold (news and the calendar are scanned once, with gold)."""
    from app.data import markets

    out = {}
    with session_scope() as db:
        syms = markets.extra(db)
    if not syms:
        return out
    with one_scan_at_a_time() as got:
        if not got:
            return {"skipped": "another alert scan is running"}
        return _scan_each(syms, out)


def _scan_each(syms: list[str], out: dict) -> dict:
    for sym in syms:
        try:
            with session_scope() as db:
                out[sym] = service.scan(db, sym, only=service.MARKET_RULES)
        except Exception as e:  # noqa: BLE001 - one market's problem must not stop the others
            out[sym] = {"error": f"{type(e).__name__}: {e}"[:300]}
    return out
