"""MT5 bridge client and Binance adapter against local fakes (httpx.MockTransport). The prices are
invented; nothing here reaches MT5 or Binance."""

from datetime import UTC, datetime, timedelta

import httpx
import pytest

from app.data import instruments
from app.data.providers import mt5 as m
from app.data.providers.base import ProviderBadResponse, ProviderNotConfigured
from app.data.providers.binance import BinanceClient
from app.data.validation import validate_candle

NOW = datetime(2026, 12, 2, 10, 30, tzinfo=UTC)  # a Wednesday


@pytest.fixture(autouse=True)
def _clock(monkeypatch):
    monkeypatch.setattr(m, "utcnow", lambda: NOW)
    import app.data.providers.binance as b

    monkeypatch.setattr(b, "utcnow", lambda: NOW)


def bridge(names=("EURUSD.pro", "USDJPY", "GBPUSDm", "GBPUSD.raw"), h1_hours=24 * 10, seen=None):
    def h(req: httpx.Request):
        if seen is not None:
            seen.append(req)
        assert req.headers["X-Bridge-Token"] == "tok"
        if req.url.path == "/symbols":
            return httpx.Response(200, json={"symbols": list(names)})
        if req.url.path == "/rates":
            q = req.url.params
            step = {"M5": 300, "M15": 900, "M30": 1800, "H1": 3600}[q["timeframe"]]
            n = min(int(q["count"]), h1_hours if q["timeframe"] == "H1" else 10_000)
            last = int(NOW.timestamp()) // step * step
            bars = [
                {"t": last - step * i, "o": 1.1 + i * 1e-4, "h": 1.2 + i * 1e-4, "l": 1.0, "c": 1.15, "v": 10}
                for i in reversed(range(n))
            ]
            return httpx.Response(
                200, json={"symbol": q["symbol"], "timeframe": q["timeframe"], "bars": bars}
            )
        if req.url.path == "/tick":
            return httpx.Response(
                200,
                json={
                    "symbol": req.url.params["symbol"],
                    "t": int(NOW.timestamp()) - 2,
                    "bid": 1.1,
                    "ask": 1.1001,
                },
            )
        return httpx.Response(404, json={"error": "x"})

    return m.Mt5Client("http://bridge", "tok", transport=httpx.MockTransport(h))


async def test_needs_the_token():
    with pytest.raises(ProviderNotConfigured, match="MT5_BRIDGE_TOKEN"):
        m.Mt5Client("http://bridge", "")


async def test_broker_symbol_names_are_found():
    c = bridge()
    assert await c.broker_symbol("EURUSD") == "EURUSD.pro"
    assert await c.broker_symbol("USDJPY") == "USDJPY"
    assert await c.broker_symbol("GBPUSD") == "GBPUSDm"  # the shortest match
    with pytest.raises(ProviderBadResponse, match="MT5_SYMBOLS"):
        await c.broker_symbol("AUDUSD")
    c2 = m.Mt5Client(
        "http://b", "tok", symbols={"AUDUSD": "AUDUSD_i"}, transport=httpx.MockTransport(lambda r: None)
    )
    assert await c2.broker_symbol("AUDUSD") == "AUDUSD_i"


async def test_native_bars_are_utc_and_only_finished_ones_are_complete():
    bars = await bridge().candles("EURUSD", "M15", count=4)
    assert len(bars) == 4 and bars[-1].ts == datetime(2026, 12, 2, 10, 30, tzinfo=UTC)
    assert [b.complete for b in bars] == [True, True, True, False]
    assert all(validate_candle(b, NOW).status.value == "valid" for b in bars)


async def test_h4_d1_w1_are_built_from_h1_on_utc_boundaries():
    c = bridge()
    h4 = await c.candles("EURUSD", "H4", count=5)
    assert all(b.ts.hour % 4 == 0 for b in h4) and h4[-1].ts == datetime(2026, 12, 2, 8, tzinfo=UTC)
    assert h4[-1].complete is False and h4[-2].complete is True
    d1 = await c.candles("EURUSD", "D1", count=5)
    assert all((b.ts.hour, b.ts.minute) == (0, 0) for b in d1)
    assert all(validate_candle(b, NOW).status.value == "valid" for b in h4 + d1)
    # The high is the highest H1 high in the day, the open the first H1 open.
    w1 = await c.candles("EURUSD", "W1", count=1)
    assert all(b.ts.weekday() == 0 and b.ts.hour == 0 for b in w1)


async def test_aggregation_drops_the_possibly_partial_first_group():
    h1 = [
        m.Candle(
            "EURUSD", "H1", datetime(2026, 12, 1, h, tzinfo=UTC), *(m.Decimal("1"),) * 4, 1, True, "mt5", NOW
        )
        for h in range(2, 24)
    ] + [
        m.Candle(
            "EURUSD", "H1", datetime(2026, 12, 2, h, tzinfo=UTC), *(m.Decimal("1"),) * 4, 1, True, "mt5", NOW
        )
        for h in range(10)
    ]
    d1 = m.aggregate(h1, "D1", "EURUSD", NOW)
    assert [b.ts.day for b in d1] == [2] and d1[0].volume == 10


async def test_incremental_fetch_asks_only_for_what_is_new():
    seen = []
    c = bridge(seen=seen)
    await c.candles("EURUSD", "M5", start=NOW - timedelta(minutes=30))
    assert int(seen[-1].url.params["count"]) == 8


async def test_quotes():
    [q] = await bridge().quotes(["EURUSD"])
    assert q.bid < q.ask and q.ts == NOW - timedelta(seconds=2) and q.provider == "mt5"


async def test_binance_klines_and_book():
    def h(req: httpx.Request):
        assert req.url.host == "data-api.binance.vision" and req.method == "GET"
        if req.url.path == "/api/v3/klines":
            assert req.url.params["symbol"] == "BTCUSDT" and req.url.params["interval"] == "1h"
            t = int((NOW - timedelta(hours=2)).replace(minute=0).timestamp() * 1000)
            row = lambda ts: [
                ts,
                "90000.0",
                "90500.5",
                "89900.1",
                "90100.0",
                "12.5",
                ts + 3599999,
                "0",
                1,
                "0",
                "0",
                "0",
            ]
            return httpx.Response(200, json=[row(t), row(t + 3_600_000), row(t + 7_200_000)])
        return httpx.Response(200, json={"symbol": "BTCUSDT", "bidPrice": "90100.00", "askPrice": "90100.01"})

    c = BinanceClient(transport=httpx.MockTransport(h))
    bars = await c.candles("BTCUSD", "H1", count=3)
    assert [b.complete for b in bars] == [True, True, False] and bars[0].volume == 12
    assert all(validate_candle(b, NOW).status.value == "valid" for b in bars)
    [q] = await c.quotes(["BTCUSD"])
    assert float(q.ask - q.bid) == pytest.approx(0.01)


def test_usd_conversion():
    assert instruments.usd_per_quote("EURUSD", 1.1) == 1.0
    assert instruments.usd_per_quote("USDJPY", 150.0) == pytest.approx(1 / 150)
    assert instruments.usd_per_quote("BTCUSD", 90000) == 1.0


def test_price_sources():
    from app.data.queries import primary_provider

    assert primary_provider("EURUSD") == "mt5" and primary_provider("BTCUSD") == "binance"
    assert primary_provider("XAUUSD") == primary_provider()
