"""Paper execution maths for markets other than gold (pure functions, invented numbers)."""

from datetime import UTC, datetime

import pytest

from app.data import instruments
from app.paper import engine

FX = engine.Costs(
    spread=0.0001,
    slippage=0.00002,
    commission_per_oz=0.0,
    swap_long_per_oz=0.000005,
    swap_short_per_oz=0.000005,
    latency_seconds=2,
    tp_trade_through=0.00002,
)


def test_eurusd_size_is_in_units_rounded_to_the_contract_step():
    # 1% of 10,000 USD over a 50-pip stop (+ half spread + slippage) per unit, in steps of 1000 units.
    qty, note = engine.size(10_000, 1.10000, 1.09500, 1.0, 10.0, 1000, FX, 1000, 1.0, "units")
    per_unit = 0.005 + 0.00005 + 0.00002
    assert qty == int(100 / per_unit / 1000) * 1000 and note is None


def test_usd_quoted_pairs_convert_risk_to_dollars():
    # USDJPY at 150: a 0.50 yen stop on one unit risks 0.50/150 USD.
    k = instruments.usd_per_quote("USDJPY", 150.0)
    assert k == pytest.approx(1 / 150)
    c = engine.Costs(0.01, 0.002, 0.0, 0.0, 0.0, 2, 0.002)
    qty, _ = engine.size(10_000, 150.0, 149.5, 1.0, 10.0, 1000, c, 1000, k, "units")
    assert qty == int(100 / ((0.5 + 0.005 + 0.002) / 150) / 1000) * 1000
    # Leverage caps the USD notional (units of USD for USDJPY), not the yen amount.
    capped, why = engine.size(10_000, 150.0, 149.999, 1.0, 10.0, 1000, c, 1000, k, "units")
    assert capped == 100_000 and why == "capped by the leverage limit"


def test_pnl_is_converted_to_usd_at_the_exit():
    p = engine.pnl("long", 10_000, 150.0, 151.0, 150.0, 151.0, 0, engine.Costs(0, 0, 0, 0, 0, 0, 0), 1 / 151)
    assert p["net_pnl"] == pytest.approx(10_000 / 151, abs=0.01)


def test_below_minimum_names_the_unit():
    qty, why = engine.size(100, 50_000, 40_000, 0.01, 10, 0.0001, FX, 0.0001, 1.0, "coins")
    assert qty == 0 and "coins" in why


def test_crypto_financing_rolls_at_midnight_utc_every_day():
    start = datetime(2026, 3, 6, 23, 0, tzinfo=UTC)  # Friday
    assert engine.rollovers(start, datetime(2026, 3, 6, 23, 59, tzinfo=UTC), "utc") == 0
    assert engine.rollovers(start, datetime(2026, 3, 7, 0, 0, tzinfo=UTC), "utc") == 1
    assert engine.rollovers(start, datetime(2026, 3, 9, 1, 0, tzinfo=UTC), "utc") == 3  # weekends count


def test_price_formats_follow_the_instrument():
    assert instruments.fmt_price("EURUSD", 1.1) == "1.10000"
    assert instruments.fmt_price("USDJPY", 150.1234) == "150.123"
    assert instruments.fmt_price("XAUUSD", 2000) == "2000.00"
    assert instruments.fmt_price("XRPUSD", 0.5) == "0.5000"
