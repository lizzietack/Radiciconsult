"""Pipeline WIRING test: sync job -> adapter -> validation -> Postgres -> query layer.

Provider HTTP responses here are simulated, so this verifies our plumbing only. It is NOT evidence of a
live provider integration (that is tests/live). DB writes are rolled back and provider-status writes are
captured in memory, so the real dashboard never shows a simulated success.
"""

from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.data import queries, sync
from app.data.providers import oanda as oanda_mod
from app.data.providers import twelvedata as td_mod
from app.db.session import get_engine

pytestmark = pytest.mark.integration


@pytest.fixture
def env(monkeypatch):
    conn = get_engine().connect()
    trans = conn.begin()
    db = Session(bind=conn, join_transaction_mode="create_savepoint")

    @contextmanager
    def scope():
        yield db

    recorded = []
    monkeypatch.setattr(sync, "session_scope", scope)
    monkeypatch.setattr(sync.status, "record", lambda *a, **k: recorded.append((a, k)))
    yield db, recorded
    db.close()
    trans.rollback()
    conn.close()


def _fake_oanda(handler, monkeypatch):
    real = oanda_mod.OandaClient

    def factory():
        return real("simulated-token", transport=httpx.MockTransport(handler))

    monkeypatch.setattr(get_settings(), "market_data_provider", "oanda")
    monkeypatch.setattr(sync, "_oanda", factory)


def _fake_twelvedata(handler, monkeypatch):
    real = td_mod.TwelveDataClient
    requests = []

    def wrapped(req):
        requests.append(req)
        return handler(req)

    def factory():
        return real("simulated-key", transport=httpx.MockTransport(wrapped))

    monkeypatch.setattr(get_settings(), "market_data_provider", "twelvedata")
    monkeypatch.setattr(sync, "_twelvedata", factory)
    return requests


def _td_series_handler(req: httpx.Request) -> httpx.Response:
    end = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    vals = [
        {
            "datetime": (end - timedelta(hours=i)).strftime("%Y-%m-%d %H:%M:%S"),
            "open": "2650.0",
            "high": "2652.0",
            "low": "2649.0",
            "close": "2651.0",
        }
        for i in range(24, -1, -1)
    ]
    return httpx.Response(
        200, json={"meta": {"symbol": "XAU/USD", "interval": "1h"}, "values": vals, "status": "ok"}
    )


def _candles_handler(req: httpx.Request) -> httpx.Response:
    end = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    bars = []
    for i in range(48, 0, -1):
        t = end - timedelta(hours=i)
        bars.append(
            {
                "complete": True,
                "volume": 100,
                "time": t.strftime("%Y-%m-%dT%H:%M:%S.000000000Z"),
                "mid": {"o": "2650.0", "h": "2652.0", "l": "2649.0", "c": "2651.0"},
            }
        )
    return httpx.Response(200, json={"instrument": "XAU_USD", "granularity": "H1", "candles": bars})


async def test_candle_sync_stores_and_serves(env, monkeypatch):
    db, recorded = env
    _fake_oanda(_candles_handler, monkeypatch)
    res = await sync.sync_candles(["H1"], ["XAUUSD"])
    assert res["ok"], res
    assert res["results"]["XAUUSD:H1"]["stored"] == 48
    served = queries.candles(db, "XAUUSD", "H1", limit=1000)
    assert len(served["candles"]) >= 48
    assert recorded[-1][0][:3] == ("oanda", "candles:H1", "ok")


async def test_provider_outage_recorded_not_converted_to_data(env, monkeypatch):
    db, recorded = env
    before = len(queries.candles(db, "XAUUSD", "H1", limit=5000)["candles"])
    _fake_oanda(lambda r: httpx.Response(503, json={"errorMessage": "down"}), monkeypatch)
    res = await sync.sync_candles(["H1"], ["XAUUSD"])
    assert len(queries.candles(db, "XAUUSD", "H1", limit=5000)["candles"]) == before
    assert res == {
        "ok": False,
        "provider": "oanda",
        "job": "candles:H1",
        "error": "unavailable",
        "detail": "HTTP 503: down",
    }
    assert recorded[-1][0][2] == "unavailable"


async def test_missing_credentials_reported(env):
    _, recorded = env
    res = await sync.sync_news()
    assert res["ok"] is False and res["error"] == "not_configured"
    assert recorded[-1][0][:3] == ("finnhub", "news", "not_configured")


async def test_twelvedata_candles_and_quote_pipeline(env, monkeypatch):
    db, recorded = env
    _fake_twelvedata(_td_series_handler, monkeypatch)
    res = await sync.sync_candles(["H1"], ["XAUUSD"])
    assert res["ok"], res
    assert res["results"]["XAUUSD:H1"]["stored"] == 25
    served = queries.candles(db, "XAUUSD", "H1", limit=1000)
    assert served["provider"] == "twelvedata" and served["volume_type"] == "none"
    assert served["candles"][-1]["complete"] is False  # the bar still forming
    assert recorded[-1][0][:3] == ("twelvedata", "candles:H1", "ok")

    stamp = int(datetime.now(UTC).timestamp()) - 30
    quote = {"symbol": "XAU/USD", "close": "2651.25", "timestamp": stamp, "is_market_open": True}
    _fake_twelvedata(lambda r: httpx.Response(200, json=quote), monkeypatch)
    res = await sync.sync_quotes()
    assert res["ok"] and res["stored"] == 1, res
    q = next(x for x in queries.latest_quotes(db) if x["instrument"] == "XAUUSD")
    assert q["provider"] == "twelvedata" and q["spread"] is None and q["mid"] == 2651.25


async def test_twelvedata_error_body_recorded_not_stored(env, monkeypatch):
    db, recorded = env
    before = len(queries.candles(db, "XAUUSD", "H1", limit=5000, provider="twelvedata")["candles"])
    body = {"code": 401, "message": "simulated invalid key", "status": "error"}
    _fake_twelvedata(lambda r: httpx.Response(200, json=body), monkeypatch)
    res = await sync.sync_candles(["H1"], ["XAUUSD"])
    assert res["ok"] is False and res["error"] == "auth_error" and res["provider"] == "twelvedata"
    assert len(queries.candles(db, "XAUUSD", "H1", limit=5000, provider="twelvedata")["candles"]) == before
    assert recorded[-1][0][:3] == ("twelvedata", "candles:H1", "auth_error")


async def test_closed_market_skips_requests_once_backfilled(env, monkeypatch):
    requests = _fake_twelvedata(_td_series_handler, monkeypatch)
    await sync.sync_candles(["H1"], ["XAUUSD"])  # backfill always runs
    assert len(requests) == 1
    monkeypatch.setattr(sync, "_recently_open", lambda sym, now: False)
    res = await sync.sync_candles(["H1"], ["XAUUSD"], skip_when_closed=True)
    assert res["skipped"] == "market_closed" and len(requests) == 1
    res = await sync.sync_quotes(skip_when_closed=True)
    assert res == {"ok": True, "skipped": "market_closed"} and len(requests) == 1


def test_beat_schedule_per_provider():
    from celery.schedules import crontab

    from app.workers.celery_app import build_schedule

    td = build_schedule(True, "twelvedata")
    assert isinstance(td["quotes"]["schedule"], crontab)
    assert td["quotes"]["kwargs"] == {"skip_when_closed": True}
    assert td["candles-H4-D1-W1"]["args"] == [["H4", "D1", "W1"]]
    oa = build_schedule(True, "oanda")
    assert oa["quotes"]["schedule"] == 15.0
    assert set(build_schedule(False, "twelvedata")) == {
        f"heartbeat-{q}" for q in ("agents", "market", "news", "paper")
    }


async def test_backfill_fills_only_empty_series_and_waits_out_rate_limits(env, monkeypatch):
    def usdcad(req):  # USDCAD: not synced by default, so no real stored data can interfere
        resp = _td_series_handler(req)
        body = resp.json() | {"meta": {"symbol": "USD/CAD", "interval": "1h"}}
        for v in body["values"]:
            v.update(open="1.36", high="1.37", low="1.35", close="1.365")
        return httpx.Response(200, json=body)

    requests = _fake_twelvedata(usdcad, monkeypatch)
    monkeypatch.setattr(sync, "market_symbols", lambda provider=None: ["USDCAD"])
    calls: list[list[str]] = []
    real = sync.sync_candles
    limited = {"H4": 1}  # first H4 attempt is refused by the local budget

    async def wrapped(tfs, symbols=None, **kw):
        calls.append(tfs)
        if limited.get(tfs[0]):
            limited[tfs[0]] -= 1
            return {"ok": False, "error": "rate_limited"}
        if (
            tfs[0] != "H1"
        ):  # the simulated handler serves H1 only; other timeframes count as already backfilled
            return {"ok": True, "results": {}}
        return await real(tfs, symbols, **kw)

    monkeypatch.setattr(sync, "sync_candles", wrapped)
    res = await sync.backfill_missing(pause_seconds=0)
    assert res["ok"], res
    assert calls.count(["H4"]) == 2  # retried after the refusal
    assert len(requests) == 1
    # Second run: H1 now has data, so it is not fetched again.
    calls.clear()
    await sync.backfill_missing(pause_seconds=0)
    assert ["H1"] not in calls


def test_scheduler_start_queues_startup_sync(monkeypatch):
    from app.workers import celery_app as mod

    sent = []
    monkeypatch.setattr(mod.celery_app, "send_task", lambda name, **kw: sent.append(name))
    mod._startup_sync()
    assert sent == list(mod.STARTUP_TASKS)
    monkeypatch.setattr(get_settings(), "data_sync_enabled", False)
    sent.clear()
    mod._startup_sync()
    assert sent == []
