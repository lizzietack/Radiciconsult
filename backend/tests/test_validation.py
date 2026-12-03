from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest

from app.data.market_hours import is_open
from app.data.news_rules import content_hash, topics
from app.data.types import Candle, NewsRecord, Quote, ValidationStatus
from app.data.validation import (
    compare_providers,
    freshness,
    validate_candle,
    validate_news,
    validate_quote,
    validate_series,
)

# Wednesday 2026-12-02 14:00 UTC: gold market open
WED = datetime(2026, 12, 2, 14, 0, tzinfo=UTC)
# Saturday 2026-12-05 12:00 UTC: closed
SAT = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)


def bar(ts, o="2650", h="2652", lo="2649", c="2651", tf="M5", sym="XAUUSD", provider="oanda", complete=True):
    return Candle(sym, tf, ts, D(o), D(h), D(lo), D(c), 100, complete, provider, ts)


def series(start, n, tf="M5", step=timedelta(minutes=5)):
    return [bar(start + i * step, tf=tf) for i in range(n)]


# ---------- market hours ----------


@pytest.mark.parametrize(
    ("t", "cls", "expected"),
    [
        (WED, "metal", True),
        (SAT, "metal", False),
        (SAT, "crypto", True),
        (datetime(2026, 12, 4, 21, 30, tzinfo=UTC), "fx", True),  # Fri 16:30 NY (EST), before close
        (datetime(2026, 12, 6, 22, 30, tzinfo=UTC), "fx", True),  # Sun 17:30 NY
        (datetime(2026, 12, 6, 22, 30, tzinfo=UTC), "metal", False),  # metals reopen 18:00 NY
        (datetime(2026, 12, 2, 22, 30, tzinfo=UTC), "metal", False),  # daily break 17:00-18:00 NY
    ],
)
def test_market_hours(t, cls, expected):
    assert is_open(cls, t) is expected


def test_market_hours_summer_time():
    # July: New York is UTC-4, so Friday close is 21:00 UTC
    assert is_open("fx", datetime(2026, 7, 10, 20, 30, tzinfo=UTC)) is True
    assert is_open("fx", datetime(2026, 7, 10, 21, 30, tzinfo=UTC)) is False


def test_market_hours_friday_close():
    assert is_open("fx", datetime(2026, 12, 4, 22, 30, tzinfo=UTC)) is False  # Fri 17:30 NY


# ---------- candle checks ----------


def test_valid_candle():
    assert validate_candle(bar(WED), WED).status == ValidationStatus.VALID


@pytest.mark.parametrize(
    ("kw", "code"),
    [
        ({"h": "2648"}, "ohlc_inconsistent"),
        ({"lo": "2655"}, "ohlc_inconsistent"),
        ({"o": "0", "lo": "0"}, "non_positive_price"),
    ],
)
def test_invalid_candles_rejected(kw, code):
    r = validate_candle(bar(WED, **kw), WED)
    assert r.status == ValidationStatus.REJECTED and r.issues[0]["code"] == code


def test_future_and_misaligned_timestamps_rejected():
    assert validate_candle(bar(WED + timedelta(hours=1)), WED).issues[0]["code"] == "future_timestamp"
    assert (
        validate_candle(bar(WED + timedelta(minutes=3)), WED + timedelta(hours=1)).issues[0]["code"]
        == "misaligned_timestamp"
    )
    weekly = bar(datetime(2026, 12, 2, tzinfo=UTC), tf="W1")  # a Wednesday
    assert validate_candle(weekly, WED).status == ValidationStatus.REJECTED


def test_unknown_instrument_rejected():
    with pytest.raises(ValueError):
        validate_candle(bar(WED, sym="FOOBAR"), WED)


# ---------- series checks ----------


def test_duplicates_rejected():
    s = series(WED - timedelta(hours=1), 6)
    s.append(s[2])
    r = validate_series(s, WED)
    assert r.status == ValidationStatus.REJECTED
    assert any(i["code"] == "duplicate_timestamps" for i in r.issues)


def test_gap_while_open_flagged():
    s = series(WED - timedelta(hours=2), 24)
    del s[10:14]
    r = validate_series(s, WED)
    gap = next(i for i in r.issues if i["code"] == "missing_bars")
    assert gap["count"] == 4 and r.status == ValidationStatus.WARNING


def test_weekend_gap_not_flagged():
    fri = datetime(2026, 12, 4, 21, 45, tzinfo=UTC)  # 16:45 NY Friday, just before close
    sun = datetime(2026, 12, 6, 23, 0, tzinfo=UTC)  # 18:00 NY Sunday, metals reopen
    s = series(fri, 3) + series(sun, 3)
    r = validate_series(s, sun + timedelta(minutes=20))
    assert not [i for i in r.issues if i["code"] == "missing_bars"], r.issues


def test_spike_flagged_not_removed():
    s = series(WED - timedelta(hours=4), 40)
    s[20] = bar(s[20].ts, h="2750")
    r = validate_series(s, WED)
    assert any(i["code"] == "suspicious_spike" for i in r.issues)
    assert r.status == ValidationStatus.WARNING


def test_mixed_series_rejected():
    s = series(WED - timedelta(hours=1), 3) + [bar(WED - timedelta(hours=1), tf="H1")]
    assert validate_series(s, WED).status == ValidationStatus.REJECTED


# ---------- freshness (scenario: market data becomes stale) ----------


def test_fresh_series():
    s = series(WED - timedelta(minutes=50), 10)
    assert freshness(s, WED)["status"] == "fresh"


def test_stale_series_while_market_open():
    s = series(WED - timedelta(hours=3), 10)
    assert freshness(s, WED)["status"] == "stale"


def test_old_series_on_weekend_is_market_closed_not_stale():
    fri_close = datetime(2026, 12, 4, 21, 55, tzinfo=UTC)
    s = series(fri_close - timedelta(minutes=45), 10)
    assert freshness(s, SAT)["status"] == "market_closed"


def test_missing_series():
    assert freshness([], WED)["status"] == "missing"


# ---------- quotes ----------


def q(ts, bid="2650.1", ask="2650.4"):
    return Quote("XAUUSD", ts, D(bid), D(ask), True, "oanda", ts)


def test_quote_crossed_rejected():
    assert validate_quote(q(WED, bid="2651", ask="2650"), WED).status == ValidationStatus.REJECTED


def test_quote_stale_when_open_rejected_but_closed_only_warned():
    assert validate_quote(q(WED - timedelta(minutes=10)), WED).issues[0]["code"] == "stale"
    r = validate_quote(q(SAT - timedelta(hours=10)), SAT)
    assert r.status == ValidationStatus.WARNING and r.issues[0]["code"] == "market_closed"


# ---------- provider discrepancy ----------


def test_provider_discrepancy_flagged():
    a = [bar(WED, c="2651", provider="oanda")]
    b = [bar(WED, c="2660", h="2660", provider="other")]
    r = compare_providers(a, b)
    assert r.issues and r.issues[0]["code"] == "provider_discrepancy"
    assert not compare_providers(a, [bar(WED, c="2651.5", provider="other")]).issues


# ---------- news ----------


def news(title="Gold climbs as Fed signals cuts", url="https://example.com/x", published=WED):
    return NewsRecord("finnhub", "1", "Reuters", url, title, "", "general", published, WED)


def test_news_future_rejected_and_bad_url_rejected():
    assert validate_news(news(published=WED + timedelta(hours=1)), WED).status == ValidationStatus.REJECTED
    assert validate_news(news(url="javascript:alert(1)"), WED).status == ValidationStatus.REJECTED


def test_syndicated_duplicates_share_hash():
    assert content_hash("Gold climbs as Fed signals cuts!") == content_hash(
        "  gold CLIMBS as fed signals cuts "
    )
    assert content_hash("Gold climbs") != content_hash("Gold falls")


def test_topics():
    tags, score = topics("Gold climbs as Fed signals cuts", "Treasury yields fall")
    assert {"gold", "fed", "yields"} <= set(tags) and score >= 5
