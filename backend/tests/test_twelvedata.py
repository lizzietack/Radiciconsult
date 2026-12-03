"""Twelve Data adapter parsing, error mapping and the local credit budget.

Responses mirror Twelve Data's documented formats. They do not prove live integration; see tests/live.
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx
import pytest

from app.data.credits import CreditBudget
from app.data.providers.base import (
    ProviderAccessDenied,
    ProviderAuthError,
    ProviderBadResponse,
    ProviderNotConfigured,
    ProviderRateLimited,
    ProviderUnavailable,
)
from app.data.providers.twelvedata import TwelveDataClient, bar_open, check_body, parse_datetime
from app.data.types import Quote


def _client(handler, **kw):
    return TwelveDataClient("td-simulated-key", transport=httpx.MockTransport(handler), **kw)


def _series(symbol="XAU/USD", interval="1h", values=None):
    return {
        "meta": {
            "symbol": symbol,
            "interval": interval,
            "currency_base": "Gold Spot",
            "type": "Physical Currency",
        },
        "values": values
        if values is not None
        else [
            {
                "datetime": "2026-12-02 14:00:00",
                "open": "2654.88",
                "high": "2656.0",
                "low": "2653.5",
                "close": "2655.5",
            },
            {
                "datetime": "2026-12-02 13:00:00",
                "open": "2650.1",
                "high": "2655.4",
                "low": "2648.0",
                "close": "2654.88",
            },
        ],
        "status": "ok",
    }


async def test_candles_parsed_sorted_and_key_in_header_not_url():
    seen = []

    def handler(req):
        seen.append(req)
        return httpx.Response(200, json=_series())

    c = _client(handler)
    out = await c.candles("XAUUSD", "H1", count=2)
    await c.aclose()
    assert [x.ts for x in out] == [
        datetime(2026, 12, 2, 13, tzinfo=UTC),
        datetime(2026, 12, 2, 14, tzinfo=UTC),
    ]
    assert out[0].close == Decimal("2654.88") and out[0].volume is None and out[0].provider == "twelvedata"
    assert all(x.complete for x in out)  # both bars ended long before "now"
    req = seen[0]
    assert req.url.path == "/time_series"
    assert req.url.params["symbol"] == "XAU/USD" and req.url.params["interval"] == "1h"
    assert req.url.params["timezone"] == "UTC"
    assert "apikey" not in str(req.url) and "td-simulated-key" not in str(req.url)
    assert req.headers["Authorization"] == "apikey td-simulated-key"


async def test_forming_bar_is_incomplete():
    now = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    vals = [
        {"datetime": now.strftime("%Y-%m-%d %H:%M:%S"), "open": "1", "high": "2", "low": "1", "close": "2"}
    ]
    c = _client(lambda r: httpx.Response(200, json=_series(values=vals)))
    (bar,) = await c.candles("XAUUSD", "H1")
    await c.aclose()
    assert bar.complete is False


async def test_start_date_sent_in_utc():
    seen = []

    def handler(req):
        seen.append(req)
        return httpx.Response(200, json=_series(values=[]))

    c = _client(handler)
    await c.candles("XAUUSD", "H1", start=datetime(2026, 12, 2, 13, tzinfo=UTC))
    await c.aclose()
    assert seen[0].url.params["start_date"] == "2026-12-02 13:00:00"


@pytest.mark.parametrize(
    "body",
    [_series(symbol="XAG/USD"), _series(interval="4h"), {"meta": {"symbol": "XAU/USD", "interval": "1h"}}],
)
async def test_identity_mismatch_or_missing_values_rejected(body):
    c = _client(lambda r: httpx.Response(200, json=body))
    with pytest.raises(ProviderBadResponse):
        await c.candles("XAUUSD", "H1")
    await c.aclose()


@pytest.mark.parametrize(
    ("code", "exc"),
    [
        (401, ProviderAuthError),
        (403, ProviderAccessDenied),
        (429, ProviderRateLimited),
        (500, ProviderUnavailable),
        (400, ProviderBadResponse),
        (404, ProviderBadResponse),
    ],
)
async def test_error_body_with_http_200_is_mapped(code, exc):
    body = {"code": code, "message": "simulated", "status": "error"}
    c = _client(lambda r: httpx.Response(200, json=body))
    with pytest.raises(exc):
        await c.candles("XAUUSD", "H1")
    await c.aclose()


@pytest.mark.parametrize(
    ("status", "exc"), [(401, ProviderAuthError), (429, ProviderRateLimited), (503, ProviderUnavailable)]
)
async def test_http_errors_mapped(status, exc):
    c = _client(lambda r: httpx.Response(status, json={"code": status, "message": "x", "status": "error"}))
    with pytest.raises(exc):
        await c.quotes(["XAUUSD"])
    await c.aclose()


def test_requires_key():
    with pytest.raises(ProviderNotConfigured):
        TwelveDataClient("")


def test_datetime_and_weekly_label_normalisation():
    assert parse_datetime("2026-12-02") == datetime(2026, 12, 2, tzinfo=UTC)
    with pytest.raises(ProviderBadResponse):
        parse_datetime("02/12/2026")
    monday = datetime(2026, 11, 30, tzinfo=UTC)
    assert bar_open(datetime(2026, 11, 29, tzinfo=UTC), "W1") == monday  # Sunday label -> next Monday
    assert bar_open(datetime(2026, 12, 4, tzinfo=UTC), "W1") == monday  # Friday label -> its Monday
    assert bar_open(monday, "W1") == monday
    assert bar_open(datetime(2026, 12, 4, 13, tzinfo=UTC), "H1") == datetime(2026, 12, 4, 13, tzinfo=UTC)


async def test_single_quote_is_last_price_without_spread():
    stamp = 1764770400
    body = {
        "symbol": "XAU/USD",
        "close": "2655.12",
        "timestamp": stamp - 60,
        "last_quote_at": stamp,
        "is_market_open": True,
    }
    c = _client(lambda r: httpx.Response(200, json=body))
    (q,) = await c.quotes(["XAUUSD"])
    await c.aclose()
    assert q.instrument == "XAUUSD" and q.bid == q.ask == Decimal("2655.12")
    assert q.quote_type == "last" and q.spread is None and q.tradeable
    assert q.ts == datetime.fromtimestamp(stamp, UTC)


async def test_batch_quotes_and_per_symbol_errors():
    ok = {"symbol": "XAU/USD", "close": "2655.12", "timestamp": 1764770400, "is_market_open": False}
    body = {"XAU/USD": ok, "EUR/USD": {"code": 403, "message": "plan", "status": "error"}}
    c = _client(lambda r: httpx.Response(200, json=body))
    with pytest.raises(ProviderAccessDenied):
        await c.quotes(["XAUUSD", "EURUSD"])
    await c.aclose()
    body["EUR/USD"] = {"symbol": "EUR/USD", "close": "1.05", "timestamp": 1764770400, "is_market_open": False}
    c = _client(lambda r: httpx.Response(200, json=body))
    out = await c.quotes(["XAUUSD", "EURUSD"])
    await c.aclose()
    assert {q.instrument for q in out} == {"XAUUSD", "EURUSD"} and not any(q.tradeable for q in out)


async def test_quote_without_timestamp_rejected():
    c = _client(lambda r: httpx.Response(200, json={"symbol": "XAU/USD", "close": "1"}))
    with pytest.raises(ProviderBadResponse):
        await c.quotes(["XAUUSD"])
    await c.aclose()


def test_check_body_ignores_ok_bodies():
    check_body({"status": "ok"})
    check_body([1, 2])


def test_bid_ask_quote_keeps_spread():
    q = Quote("XAUUSD", datetime.now(UTC), Decimal(1), Decimal("1.5"), True, "oanda", datetime.now(UTC))
    assert q.spread == Decimal("0.5")


async def test_adapter_has_no_write_methods():
    import inspect

    from app.data.providers import twelvedata

    src = inspect.getsource(twelvedata)
    assert ".post(" not in src and ".put(" not in src and ".delete(" not in src


# ---------- credit budget ----------


class FakeRedis:
    def __init__(self):
        self.d: dict[str, int] = {}

    def pipeline(self):
        return FakePipe(self)

    def mget(self, *keys):
        return [self.d.get(k) for k in keys]


class FakePipe:
    def __init__(self, r):
        self.r, self.ops = r, []

    def incrby(self, k, n):
        self.ops.append(("incr", k, n))
        return self

    def decrby(self, k, n):
        self.ops.append(("incr", k, -n))
        return self

    def expire(self, k, s):
        self.ops.append(("expire", k, s))
        return self

    def execute(self):
        out = []
        for op, k, n in self.ops:
            if op == "incr":
                self.r.d[k] = self.r.d.get(k, 0) + n
                out.append(self.r.d[k])
            else:
                out.append(True)
        return out


def test_budget_refuses_before_sending_and_does_not_count_refusals():
    b = CreditBudget("twelvedata", per_minute=3, per_day=5, client=FakeRedis())
    t = datetime(2026, 12, 3, 10, 0, tzinfo=UTC)
    b.spend(2, now=t)
    with pytest.raises(ProviderRateLimited, match="minute"):
        b.spend(2, now=t)
    assert b.usage(now=t)["minute_used"] == 2
    b.spend(1, now=t)
    later = t + timedelta(minutes=1)
    b.spend(2, now=later)
    with pytest.raises(ProviderRateLimited, match="day"):
        b.spend(1, now=later)
    assert b.usage(now=later) == {"minute_used": 2, "minute_limit": 3, "day_used": 5, "day_limit": 5}
    assert b.usage(now=t + timedelta(days=1))["day_used"] == 0


async def test_client_spends_one_credit_per_symbol_before_request():
    spent, calls = [], []

    def spend(n):
        spent.append(n)

    def handler(req):
        calls.append(req)
        return httpx.Response(200, json={})

    c = _client(handler, spend=spend)
    await c.quotes(["XAUUSD", "EURUSD", "GBPUSD"])
    await c.aclose()
    assert spent == [3] and len(calls) == 1

    def refuse(n):
        raise ProviderRateLimited("twelvedata", "budget")

    c = _client(handler, spend=refuse)
    with pytest.raises(ProviderRateLimited):
        await c.candles("XAUUSD", "H1")
    await c.aclose()
    assert len(calls) == 1  # refused locally: nothing sent
