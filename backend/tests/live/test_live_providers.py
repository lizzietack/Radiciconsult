"""Tests against the REAL provider APIs. Opt-in: LIVE_PROVIDER_TESTS=1.

Without credentials, they verify connectivity and that each provider's real rejection is mapped to the
right error type. With credentials (TWELVEDATA_API_KEY or OANDA_API_TOKEN, FRED_API_KEY, FINNHUB_API_KEY) they verify that
real data is fetched, parsed and passes validation.

    LIVE_PROVIDER_TESTS=1 pytest tests/live -v
"""

import asyncio
import os
from datetime import UTC, date, datetime, timedelta

import pytest

from app.data.providers.base import (
    ProviderAccessDenied,
    ProviderAuthError,
    ProviderBadResponse,
    ProviderRateLimited,
)
from app.data.providers.finnhub import FinnhubClient
from app.data.providers.fred import FredClient
from app.data.providers.oanda import OandaClient
from app.data.providers.twelvedata import TwelveDataClient
from app.data.types import ValidationStatus
from app.data.validation import freshness, validate_series

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(os.environ.get("LIVE_PROVIDER_TESTS") != "1", reason="set LIVE_PROVIDER_TESTS=1"),
]
OANDA = os.environ.get("OANDA_API_TOKEN", "")
TWELVEDATA = os.environ.get("TWELVEDATA_API_KEY", "")
FRED = os.environ.get("FRED_API_KEY", "")
FINNHUB = os.environ.get("FINNHUB_API_KEY", "")
needs = lambda key, name: pytest.mark.skipif(not key, reason=f"{name} not set")


# ---- connectivity + real error mapping (no credentials needed) ----


async def test_oanda_rejects_invalid_token_as_auth_error():
    c = OandaClient("invalid-token")
    with pytest.raises(ProviderAuthError):
        await c.candles("XAUUSD", "H1", count=2)
    await c.aclose()


async def test_twelvedata_rejects_invalid_key_as_auth_error():
    c = TwelveDataClient("invalid-key")
    with pytest.raises(ProviderAuthError):
        await c.candles("XAUUSD", "H1", count=2)
    await c.aclose()


def test_anthropic_rejects_invalid_key_and_judge_maps_it():
    import anthropic

    from app.agents.judge import _api_error

    c = anthropic.Anthropic(api_key="sk-ant-invalid", max_retries=0)
    with pytest.raises(anthropic.AuthenticationError) as e:
        c.messages.create(
            model="claude-opus-5-5", max_tokens=16, messages=[{"role": "user", "content": "ping"}]
        )
    assert _api_error(e.value).startswith("auth_error")


async def test_fred_rejects_invalid_key_as_bad_request():
    c = FredClient("invalid")
    with pytest.raises(ProviderBadResponse, match="api_key"):
        await c.observations("DGS10")
    await c.aclose()


async def test_finnhub_rejects_invalid_key():
    c = FinnhubClient("invalid")
    with pytest.raises((ProviderAuthError, ProviderAccessDenied)):
        await c.news()
    await c.aclose()


# ---- real data (credentials required) ----


async def _td(call):
    """Free plan: 8 credits/minute. These tests spend ~9, so wait out the minute once if refused."""
    try:
        return await call()
    except ProviderRateLimited:
        await asyncio.sleep(62)
        return await call()


@needs(TWELVEDATA, "TWELVEDATA_API_KEY")
@pytest.mark.parametrize("tf", ["M5", "M15", "M30", "H1", "H4", "D1", "W1"])
async def test_twelvedata_xauusd_candles_all_timeframes(tf):
    c = TwelveDataClient(TWELVEDATA)
    candles = await _td(lambda: c.candles("XAUUSD", tf, count=200))
    await c.aclose()
    now = datetime.now(UTC)
    assert len(candles) > 50
    rep = validate_series(candles, now)
    assert rep.status != ValidationStatus.REJECTED, rep.issues[:5]
    assert freshness(candles, now)["status"] in ("fresh", "market_closed")
    assert 500 < float(candles[-1].close) < 20000  # sanity bound for gold in USD


@needs(TWELVEDATA, "TWELVEDATA_API_KEY")
async def test_twelvedata_xauusd_quote():
    c = TwelveDataClient(TWELVEDATA)
    qs = await _td(lambda: c.quotes(["XAUUSD"]))
    await c.aclose()
    assert len(qs) == 1 and qs[0].quote_type == "last" and qs[0].spread is None
    assert 500 < float(qs[0].bid) < 20000
    assert qs[0].ts <= datetime.now(UTC) + timedelta(minutes=2)


@needs(OANDA, "OANDA_API_TOKEN")
@pytest.mark.parametrize("tf", ["M5", "M15", "M30", "H1", "H4", "D1", "W1"])
async def test_oanda_xauusd_candles_all_timeframes(tf):
    c = OandaClient(OANDA, os.environ.get("OANDA_ENVIRONMENT", "practice"))
    candles = await c.candles("XAUUSD", tf, count=200)
    await c.aclose()
    now = datetime.now(UTC)
    assert len(candles) > 50
    rep = validate_series(candles, now)
    assert rep.status != ValidationStatus.REJECTED, rep.issues
    assert freshness(candles, now)["status"] in ("fresh", "market_closed")
    assert 500 < float(candles[-1].close) < 20000  # sanity bound for gold in USD


@needs(OANDA, "OANDA_API_TOKEN")
async def test_oanda_xauusd_quote():
    c = OandaClient(
        OANDA, os.environ.get("OANDA_ENVIRONMENT", "practice"), os.environ.get("OANDA_ACCOUNT_ID", "")
    )
    qs = await c.quotes(["XAUUSD"])
    await c.aclose()
    assert qs and qs[0].ask >= qs[0].bid


@needs(FRED, "FRED_API_KEY")
async def test_fred_ten_year_yield():
    c = FredClient(FRED)
    obs = await c.observations("DGS10", date.today() - timedelta(days=30))
    cal = await c.release_calendar(date.today())
    await c.aclose()
    vals = [o.value for o in obs if o.value is not None]
    assert vals and all(-5 < float(v) < 25 for v in vals)
    assert cal, "expected upcoming CPI/NFP/GDP/PCE release dates"


@needs(FINNHUB, "FINNHUB_API_KEY")
async def test_finnhub_news_is_sourced_and_timestamped():
    c = FinnhubClient(FINNHUB)
    items = await c.news("general")
    await c.aclose()
    assert items
    assert all(i.url.startswith("http") and i.published_at.tzinfo for i in items)


@needs(FINNHUB, "FINNHUB_API_KEY")
async def test_finnhub_calendar_access_is_reported():
    c = FinnhubClient(FINNHUB)
    try:
        ev = await c.economic_calendar(date.today(), date.today() + timedelta(days=7))
        assert isinstance(ev, list)
    except ProviderAccessDenied:
        pytest.skip("economic calendar not included in this Finnhub plan (FRED fallback is used)")
    finally:
        await c.aclose()
