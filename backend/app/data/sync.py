"""Sync jobs: fetch from providers -> validate -> store -> record provider status.

Each job is safe to run repeatedly. Provider failures are recorded, never converted into data.
"""

import logging
from datetime import UTC, date, datetime, timedelta

from app.core.config import get_settings
from app.data import ingest, status
from app.data.instruments import INSTRUMENTS
from app.data.macro_series import MACRO_SERIES
from app.data.providers.base import ProviderError, ProviderNotConfigured
from app.data.providers.finnhub import FinnhubClient
from app.data.providers.fred import FredClient
from app.data.providers.oanda import OandaClient
from app.db.session import session_scope

log = logging.getLogger(__name__)
BACKFILL_BARS = 1000


def _oanda() -> OandaClient:
    s = get_settings()
    return OandaClient(
        s.oanda_api_token.get_secret_value(),
        s.oanda_environment,
        s.oanda_account_id,
        s.provider_timeout_seconds,
    )


def _fail(provider: str, job: str, e: ProviderError) -> dict:
    status.record(provider, job, e.kind, e.message)
    # A missing key is a steady state shown on the dashboard; don't spam logs on every poll.
    level = logging.DEBUG if isinstance(e, ProviderNotConfigured) else logging.WARNING
    log.log(
        level, "provider_error", extra={"provider": provider, "job": job, "kind": e.kind, "detail": e.message}
    )
    return {"ok": False, "provider": provider, "job": job, "error": e.kind, "detail": e.message}


def _oanda_symbols() -> list[str]:
    return [s for s in get_settings().market_instruments if "oanda" in INSTRUMENTS[s].provider_symbols]


async def sync_candles(timeframes: list[str], symbols: list[str] | None = None) -> dict:
    job = "candles:" + ",".join(timeframes)
    try:
        client = _oanda()
    except ProviderError as e:
        return _fail("oanda", job, e)
    results = {}
    try:
        for sym in symbols or _oanda_symbols():
            for tf in timeframes:
                with session_scope() as db:
                    last = ingest.latest_candle_ts(db, sym, tf, "oanda")
                if last is None:
                    candles = await client.candles(sym, tf, count=BACKFILL_BARS)
                else:
                    # Re-fetch from the last complete bar so its successor's completion is captured.
                    candles = await client.candles(sym, tf, start=last, count=BACKFILL_BARS)
                now = datetime.now(UTC)
                with session_scope() as db:
                    res = ingest.store_candles(db, candles, now) if candles else {"stored": 0}
                results[f"{sym}:{tf}"] = {k: v for k, v in res.items() if k != "series"} | {
                    "series_status": res.get("series", {}).get("status")
                }
    except ProviderError as e:
        return _fail("oanda", job, e)
    finally:
        await client.aclose()
    status.record("oanda", job, "ok", records=sum(r.get("stored", 0) for r in results.values()))
    return {"ok": True, "results": results}


async def sync_quotes() -> dict:
    try:
        client = _oanda()
    except ProviderError as e:
        return _fail("oanda", "quotes", e)
    try:
        quotes = await client.quotes(_oanda_symbols())
    except ProviderError as e:
        return _fail("oanda", "quotes", e)
    finally:
        await client.aclose()
    with session_scope() as db:
        res = ingest.store_quotes(db, quotes, datetime.now(UTC))
    status.record("oanda", "quotes", "ok", records=res["stored"])
    return {"ok": True, **res}


async def sync_macro(lookback_days: int = 3650) -> dict:
    s = get_settings()
    try:
        client = FredClient(s.fred_api_key.get_secret_value(), s.provider_timeout_seconds)
    except ProviderError as e:
        return _fail("fred", "macro", e)
    start = date.today() - timedelta(days=lookback_days)
    total = 0
    try:
        for sid in MACRO_SERIES:
            obs = await client.observations(sid, start)
            with session_scope() as db:
                total += ingest.store_macro(db, obs)["stored"]
    except ProviderError as e:
        return _fail("fred", "macro", e)
    finally:
        await client.aclose()
    status.record("fred", "macro", "ok", records=total)
    return {"ok": True, "stored": total}


async def sync_calendar(days_ahead: int = 21) -> dict:
    """Finnhub calendar (with times, forecasts) when the plan allows it; FRED release dates always."""
    s = get_settings()
    today = date.today()
    out: dict = {"ok": True}
    try:
        fh = FinnhubClient(s.finnhub_api_key.get_secret_value(), s.provider_timeout_seconds)
        try:
            ev = await fh.economic_calendar(today - timedelta(days=2), today + timedelta(days=days_ahead))
            with session_scope() as db:
                out["finnhub"] = ingest.store_events(db, ev)
            status.record("finnhub", "calendar", "ok", records=len(ev))
        finally:
            await fh.aclose()
    except ProviderError as e:
        out["finnhub"] = _fail("finnhub", "calendar", e)
    try:
        fr = FredClient(s.fred_api_key.get_secret_value(), s.provider_timeout_seconds)
        try:
            ev = await fr.release_calendar(today)
            with session_scope() as db:
                out["fred"] = ingest.store_events(db, ev)
            status.record("fred", "calendar", "ok", records=len(ev))
        finally:
            await fr.aclose()
    except ProviderError as e:
        out["fred"] = _fail("fred", "calendar", e)
    out["ok"] = any(isinstance(v, dict) and "stored" in v for v in out.values())
    return out


async def sync_news(categories: tuple[str, ...] = ("general", "forex")) -> dict:
    s = get_settings()
    try:
        client = FinnhubClient(s.finnhub_api_key.get_secret_value(), s.provider_timeout_seconds)
    except ProviderError as e:
        return _fail("finnhub", "news", e)
    totals = {"inserted": 0, "duplicates": 0, "rejected": 0}
    try:
        for cat in categories:
            items = await client.news(cat)
            with session_scope() as db:
                res = ingest.store_news(db, items, datetime.now(UTC))
            for k in totals:
                totals[k] += res[k]
    except ProviderError as e:
        return _fail("finnhub", "news", e)
    finally:
        await client.aclose()
    status.record("finnhub", "news", "ok", records=totals["inserted"])
    return {"ok": True, **totals}


# Poll cadence per timeframe group (seconds). OANDA's REST limits are far above this load.
CANDLE_SCHEDULE: dict[tuple[str, ...], float] = {
    ("M5", "M15"): 60.0,
    ("M30", "H1"): 300.0,
    ("H4", "D1", "W1"): 900.0,
}
