"""Sync jobs: fetch from providers -> validate -> store -> record provider status.

Each job is safe to run repeatedly. Provider failures are recorded, never converted into data.
"""

import asyncio
import logging
from datetime import UTC, datetime, timedelta

import redis

from app.core.config import get_settings
from app.data import ingest, status
from app.data.credits import CreditBudget
from app.data.instruments import INSTRUMENTS
from app.data.macro_series import MACRO_SERIES
from app.data.market_hours import is_open
from app.data.providers.base import ProviderError, ProviderNotConfigured
from app.data.providers.binance import BinanceClient
from app.data.providers.finnhub import FinnhubClient
from app.data.providers.fred import FredClient
from app.data.providers.mt5 import Mt5Client
from app.data.providers.oanda import OandaClient
from app.data.providers.twelvedata import TwelveDataClient
from app.data.timeframes import TIMEFRAMES
from app.db.session import session_scope

log = logging.getLogger(__name__)
BACKFILL_BARS = 1000
# After the market closes, keep polling this long so the final bars are captured, then pause.
CLOSED_GRACE = timedelta(minutes=30)


def _oanda() -> OandaClient:
    s = get_settings()
    return OandaClient(
        s.oanda_api_token.get_secret_value(),
        s.oanda_environment,
        s.oanda_account_id,
        s.provider_timeout_seconds,
    )


def _twelvedata() -> TwelveDataClient:
    s = get_settings()
    budget = CreditBudget(
        "twelvedata",
        s.twelvedata_credits_per_minute,
        s.twelvedata_credits_per_day,
        redis.Redis.from_url(s.redis_url, socket_timeout=3),
    )
    return TwelveDataClient(
        s.twelvedata_api_key.get_secret_value(), s.provider_timeout_seconds, spend=budget.spend
    )


def market_provider() -> str:
    return get_settings().market_data_provider


def _mt5() -> Mt5Client:
    s = get_settings()
    return Mt5Client(
        s.mt5_bridge_url, s.mt5_bridge_token.get_secret_value(), s.mt5_symbols, s.provider_timeout_seconds
    )


def client_for(provider: str):
    if provider == "twelvedata":
        return _twelvedata()
    if provider == "oanda":
        return _oanda()
    if provider == "mt5":
        return _mt5()
    if provider == "binance":
        return BinanceClient(get_settings().provider_timeout_seconds)
    raise ValueError(f"unknown provider {provider!r}")


def _market_client():
    return client_for(market_provider())


def provider_for(symbol: str) -> str:
    from app.data.queries import primary_provider

    return primary_provider(symbol)


def _fail(provider: str, job: str, e: ProviderError) -> dict:
    status.record(provider, job, e.kind, e.message)
    # A missing key is a steady state shown on the dashboard; don't spam logs on every poll.
    level = logging.DEBUG if isinstance(e, ProviderNotConfigured) else logging.WARNING
    log.log(
        level, "provider_error", extra={"provider": provider, "job": job, "kind": e.kind, "detail": e.message}
    )
    return {"ok": False, "provider": provider, "job": job, "error": e.kind, "detail": e.message}


def market_symbols(provider: str | None = None) -> list[str]:
    s = get_settings()
    provider = provider or market_provider()
    wanted = s.twelvedata_symbols if provider == "twelvedata" else s.market_instruments
    # Only the symbols this provider is the price source for (forex comes from MT5, crypto from Binance).
    return [
        sym
        for sym in wanted
        if provider in INSTRUMENTS[sym].provider_symbols and provider_for(sym) == provider
    ]


def _recently_open(symbol: str, now: datetime) -> bool:
    ac = INSTRUMENTS[symbol].asset_class
    return is_open(ac, now) or is_open(ac, now - CLOSED_GRACE)


async def sync_candles(
    timeframes: list[str], symbols: list[str] | None = None, *, skip_when_closed: bool = False
) -> dict:
    """Without symbols: gold's provider and symbols, as scheduled. With symbols: each from its own source."""
    if symbols is None:
        return await _sync_candles(market_provider(), timeframes, market_symbols(), skip_when_closed)
    by: dict[str, list[str]] = {}
    for sym in symbols:
        by.setdefault(provider_for(sym), []).append(sym)
    outs = [await _sync_candles(p, timeframes, syms, skip_when_closed) for p, syms in by.items()]
    if len(outs) == 1:
        return outs[0]
    return {"ok": all(o.get("ok") for o in outs), "by_provider": dict(zip(by, outs, strict=True))}


async def _sync_candles(
    provider: str, timeframes: list[str], symbols: list[str], skip_when_closed: bool
) -> dict:
    job = "candles:" + ",".join(timeframes)
    try:
        client = client_for(provider)
    except ProviderError as e:
        return _fail(provider, job, e)
    results = {}
    now = datetime.now(UTC)
    try:
        for sym in symbols:
            for tf in timeframes:
                with session_scope() as db:
                    last = ingest.latest_candle_ts(db, sym, tf, provider)
                if last is None:
                    candles = await client.candles(sym, tf, count=BACKFILL_BARS)
                elif skip_when_closed and not _recently_open(sym, now):
                    # Saves API credits: nothing new can arrive while the market is closed.
                    results[f"{sym}:{tf}"] = {"skipped": "market_closed"}
                    continue
                else:
                    # Re-fetch from the last complete bar so its successor's completion is captured.
                    candles = await client.candles(sym, tf, start=last, count=BACKFILL_BARS)
                with session_scope() as db:
                    res = ingest.store_candles(db, candles, datetime.now(UTC)) if candles else {"stored": 0}
                results[f"{sym}:{tf}"] = {k: v for k, v in res.items() if k != "series"} | {
                    "series_status": res.get("series", {}).get("status")
                }
    except ProviderError as e:
        return _fail(provider, job, e)
    finally:
        await client.aclose()
    if results and all("skipped" in r for r in results.values()):
        return {"ok": True, "skipped": "market_closed", "results": results}
    status.record(provider, job, "ok", records=sum(r.get("stored", 0) for r in results.values()))
    return {"ok": True, "results": results}


async def sync_quotes(symbols: list[str] | None = None, *, skip_when_closed: bool = False) -> dict:
    """Without symbols: gold's provider and symbols. With symbols: each from its own source."""
    now = datetime.now(UTC)
    if symbols is None:
        symbols = market_symbols()
    if skip_when_closed:
        symbols = [s for s in symbols if _recently_open(s, now)]
        if not symbols:
            return {"ok": True, "skipped": "market_closed"}
    by: dict[str, list[str]] = {}
    for sym in symbols:
        by.setdefault(provider_for(sym), []).append(sym)
    outs = {}
    for provider, syms in by.items():
        try:
            client = client_for(provider)
        except ProviderError as e:
            outs[provider] = _fail(provider, "quotes", e)
            continue
        try:
            quotes = await client.quotes(syms)
        except ProviderError as e:
            outs[provider] = _fail(provider, "quotes", e)
            continue
        finally:
            await client.aclose()
        with session_scope() as db:
            res = ingest.store_quotes(db, quotes, datetime.now(UTC))
        status.record(provider, "quotes", "ok", records=res["stored"])
        outs[provider] = {"ok": True, **res}
    if len(outs) == 1:
        return next(iter(outs.values()))
    return {"ok": bool(outs) and all(o.get("ok") for o in outs.values()), "by_provider": outs}


async def sync_market(symbol: str) -> dict:
    """Everything one market needs (all timeframes, then the quote), from its own source. Used when a market
    is switched on, before an on-demand run, and by the periodic sync of switched-on markets."""
    candles = await sync_candles(list(TIMEFRAMES), [symbol])
    quote = await sync_quotes([symbol])
    return {"ok": bool(candles.get("ok") and quote.get("ok")), "candles": candles, "quote": quote}


async def backfill_missing(pause_seconds: float = 62.0) -> dict:
    """First-run backfill: fetch every (symbol, timeframe) with no stored candles, one at a time.

    Scheduled jobs only refresh their own timeframes (H4/D1/W1 every 2 h on Twelve Data), so without this a
    fresh install would wait up to 2 h for those series. When the local credit budget for the minute is used
    up, it waits for the next minute instead of skipping.
    """
    provider = market_provider()
    done: dict[str, str] = {}
    for sym in market_symbols(provider):
        for tf in TIMEFRAMES:
            with session_scope() as db:
                if ingest.latest_candle_ts(db, sym, tf, provider) is not None:
                    continue
            for attempt in range(3):
                res = await sync_candles([tf], [sym])
                if res.get("error") != "rate_limited" or attempt == 2:
                    break
                await asyncio.sleep(pause_seconds)
            done[f"{sym}:{tf}"] = "ok" if res.get("ok") else res.get("error", "error")
    return {"ok": all(v == "ok" for v in done.values()), "backfilled": done}


async def load_history(timeframes: tuple[str, ...] = ("H4", "H1"), count: int = 5000) -> dict:
    """Fetch the longest history one request allows for XAUUSD (for backtests). Stored bars are upserted,
    so this only adds older bars; complete stored bars are never overwritten. One API credit per timeframe."""
    provider = market_provider()
    try:
        client = _market_client()
    except ProviderError as e:
        return _fail(provider, "history", e)
    results = {}
    try:
        for tf in timeframes:
            candles = await client.candles("XAUUSD", tf, count=count)
            with session_scope() as db:
                res = ingest.store_candles(db, candles, datetime.now(UTC)) if candles else {"stored": 0}
            results[tf] = {
                "received": len(candles),
                "stored": res.get("stored", 0),
                "rejected": res.get("rejected", 0),
            }
    except ProviderError as e:
        return _fail(provider, "history", e)
    finally:
        await client.aclose()
    status.record(provider, "history", "ok", records=sum(r["stored"] for r in results.values()))
    return {"ok": True, "results": results}


async def sync_macro(lookback_days: int = 3650) -> dict:
    s = get_settings()
    try:
        client = FredClient(s.fred_api_key.get_secret_value(), s.provider_timeout_seconds)
    except ProviderError as e:
        return _fail("fred", "macro", e)
    start = datetime.now(UTC).date() - timedelta(days=lookback_days)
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
    today = datetime.now(UTC).date()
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


async def sync_news(categories: tuple[str, ...] = ("general", "forex", "crypto")) -> dict:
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


# OANDA poll cadence per timeframe group (seconds). OANDA's REST limits are far above this load.
CANDLE_SCHEDULE: dict[tuple[str, ...], float] = {
    ("M5", "M15"): 60.0,
    ("M30", "H1"): 300.0,
    ("H4", "D1", "W1"): 900.0,
}

# Twelve Data: crontab minutes, staggered so no minute spends more than 3 credits per symbol.
# Per symbol, with the market open ~23 h/day: quotes 276 + M5/M15 276 + M30/H1 92 + H4/D1/W1 36
# = ~680 credits/day, inside the free plan's 800. Jobs pause while the market is closed.
TWELVEDATA_SCHEDULE: list[tuple[str, tuple[str, ...] | None, dict]] = [
    ("quotes", None, {"minute": "*/5"}),
    ("candles-M5-M15", ("M5", "M15"), {"minute": "1,11,21,31,41,51"}),
    ("candles-M30-H1", ("M30", "H1"), {"minute": "3,33"}),
    ("candles-H4-D1-W1", ("H4", "D1", "W1"), {"minute": "7", "hour": "*/2"}),
]
