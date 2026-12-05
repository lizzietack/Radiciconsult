"""Market registry, the Markets API and a paper trade on a non-gold market, against real Postgres.

Prices and decisions are SIMULATED (labelled as MT5 data); nothing calls MT5, Binance or Celery. This shows
the per-market plumbing, not that the MT5 bridge or Binance work with the real services.
"""

import uuid
from datetime import timedelta
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import Settings, get_settings
from app.data import markets, queries
from app.db.session import session_scope
from app.main import create_app
from app.models import AppSetting, CandleRow, QuoteRow
from app.paper import service
from tests.integration import test_paper as tp
from tests.integration.test_market_data import db  # noqa: F401

pytestmark = [pytest.mark.integration, pytest.mark.class_providers]
KEY = "test-key-0123456789abcdef-xyz"


@pytest.fixture(autouse=True)
def own_registry(monkeypatch):
    """A registry key of its own, so a running stack's switched-on markets are untouched."""
    key = f"markets.test-{uuid.uuid4().hex[:8]}"
    monkeypatch.setattr(markets, "KEY", key)
    yield
    with session_scope() as s:
        row = s.get(AppSetting, key)
        if row:
            s.delete(row)


@pytest.fixture
def api(monkeypatch):
    sent = []

    class Task:
        id = "task-1"

    from app.api.routes import markets as route

    monkeypatch.setattr(
        route.celery_app, "send_task", lambda name, args=None, **kw: sent.append((name, args)) or Task
    )
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: Settings(api_key=KEY)
    return TestClient(app, headers={"X-API-Key": KEY}), sent


def test_gold_is_always_on_and_markets_switch(db):  # noqa: F811
    assert markets.enabled(db) == ["XAUUSD"]
    assert markets.set_enabled(db, "btcusd", True) == ["XAUUSD", "BTCUSD"]
    assert markets.set_enabled(db, "EURUSD", True) == ["XAUUSD", "EURUSD", "BTCUSD"]  # catalogue order
    assert markets.extra(db) == ["EURUSD", "BTCUSD"]
    assert markets.set_enabled(db, "BTCUSD", False) == ["XAUUSD", "EURUSD"]
    with pytest.raises(ValueError, match="always on"):
        markets.set_enabled(db, "XAUUSD", False)
    with pytest.raises(ValueError, match="cannot be switched on"):
        markets.set_enabled(db, "XAGUSD", True)


def test_each_class_reads_its_own_source():
    assert queries.primary_provider("EURUSD") == "mt5"
    assert queries.primary_provider("ETHUSD") == "binance"
    assert queries.primary_provider("XAUUSD") == get_settings().market_data_provider


def test_api_switches_a_market_and_queues_its_sync(api):
    client, sent = api
    rows = {m["symbol"]: m for m in client.get("/api/v1/markets").json()["markets"]}
    assert rows["XAUUSD"]["always_on"] and rows["XAUUSD"]["enabled"]
    assert not rows["SOLUSD"]["enabled"] and rows["SOLUSD"]["provider"] == "binance"
    assert rows["USDJPY"]["unit"] == "units" and rows["USDJPY"]["provider"] == "mt5"

    assert client.post("/api/v1/markets/SOLUSD/refresh").status_code == 409  # switched off
    r = client.put("/api/v1/markets/SOLUSD", json={"enabled": True})
    assert r.status_code == 200 and r.json()["enabled"] is True
    assert sent == [("hq.market.sync_symbol", ["SOLUSD"])]
    assert client.post("/api/v1/markets/SOLUSD/refresh").status_code == 202
    assert client.post("/api/v1/markets/SOLUSD/analyse").status_code == 202
    assert sent[-1] == ("hq.agents.analyse", ["SOLUSD"])
    assert client.post("/api/v1/markets/ETHUSD/analyse").status_code == 409  # switched off
    assert client.put("/api/v1/markets/SOLUSD", json={"enabled": "yes"}).status_code == 422
    assert client.put("/api/v1/markets/XAUUSD", json={"enabled": False}).status_code == 422
    assert client.put("/api/v1/markets/ZZZZZZ", json={"enabled": True}).status_code == 404


def test_mt5_check_without_token_says_so(api, monkeypatch):
    from pydantic import SecretStr

    monkeypatch.setattr(get_settings(), "mt5_bridge_token", SecretStr(""))
    client, _ = api
    r = client.post("/api/v1/markets/mt5/check").json()
    assert r["reachable"] is False and "MT5_BRIDGE_TOKEN" in r["error"]


# ---------- paper trading on USDJPY (units, yen prices, P&L in USD) ----------


def _mt5_quote(db, at, bid, ask):  # noqa: F811
    db.add(
        QuoteRow(
            instrument="USDJPY",
            provider="mt5",
            ts=at,
            bid=D(str(bid)),
            ask=D(str(ask)),
            tradeable=True,
            retrieved_at=at,
            validation_status="valid",
            quote_type="bid_ask",
        )
    )
    db.commit()


def _mt5_m5(db, at, o, h, lo, c):  # noqa: F811
    db.add(
        CandleRow(
            instrument="USDJPY",
            timeframe="M5",
            provider="mt5",
            ts=at,
            open=D(str(o)),
            high=D(str(h)),
            low=D(str(lo)),
            close=D(str(c)),
            volume=0,
            complete=True,
            retrieved_at=at,
            validation_status="valid",
        )
    )
    db.commit()


def test_usdjpy_paper_trade_sizes_in_units_and_reports_usd(db, monkeypatch):  # noqa: F811
    from datetime import UTC, datetime

    monkeypatch.setattr(tp, "SYM", "USDJPY")
    s = get_settings()
    for k, v in (
        ("paper_trading_enabled", True),
        ("paper_starting_balance", 10_000.0),
        ("paper_latency_seconds", 2.0),
        ("paper_order_ttl_minutes", 30),
        ("paper_signal_max_age_minutes", 20),
        ("paper_max_hold_hours", 72.0),
        ("paper_max_leverage", 10.0),
        ("risk_per_trade_pct", 1.0),
        ("risk_min_rr", 1.0),
    ):
        monkeypatch.setattr(s, k, v)
    monkeypatch.setattr(service, "ACCOUNT", f"test-{uuid.uuid4().hex[:8]}")
    service.account(db)
    t = datetime.now(UTC) + timedelta(minutes=5)
    t0 = t.replace(minute=t.minute - t.minute % 5, second=0, microsecond=0)

    tp.decision(db, t0, stop=149.50, target=151.20)
    service.tick(db, "USDJPY", t0 + timedelta(seconds=10))
    _mt5_quote(db, t0 + timedelta(seconds=40), 149.995, 150.005)
    r = service.tick(db, "USDJPY", t0 + timedelta(minutes=1))
    (p,) = tp.positions(db)
    fill = 150.005 + 0.002  # ask plus the contract's slippage (0.2 pip)
    assert float(p.entry_price) == pytest.approx(fill)
    per_unit_usd = (fill - 149.50 + 0.005 + 0.002) / fill  # stop distance + half spread + slippage, in USD
    assert float(p.qty) == int(100 / per_unit_usd / 1000) * 1000
    assert any("units at 150.007" in a for a in r["actions"])
    assert float(p.risk_usd) == pytest.approx(100, abs=1.0)

    _mt5_m5(db, t0 + timedelta(minutes=5), 150.0, 151.30, 149.9, 151.1)
    service.tick(db, "USDJPY", t0 + timedelta(minutes=10))
    (p,) = tp.positions(db)
    assert (p.status, p.exit_reason) == ("closed", "target")
    usd = (151.20 - fill) * float(p.qty) / 151.20
    assert float(p.net_pnl) == pytest.approx(usd - float(p.swap), abs=0.05)

    v = service.view(db, "USDJPY")
    assert v["unit"] == "units" and v["price_decimals"] == 3
    assert v["assumptions"]["unit"] == "units" and v["assumptions"]["price_currency"] == "JPY"
    events = [
        e.message
        for e in db.scalars(select(tp.SystemEvent).where(tp.SystemEvent.source == "paper")).all()
        if "USDJPY" in e.message
    ]
    assert any("opened" in m for m in events) and any("closed (target)" in m for m in events)
