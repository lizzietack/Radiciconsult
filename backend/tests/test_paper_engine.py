"""The paper execution model (pure). Prices are invented to exercise each rule; nothing here says how the
paper account performs on real data."""

from datetime import UTC, datetime, timedelta

import pytest

from app.paper import engine, metrics

C = engine.Costs(
    spread=0.40,
    slippage=0.10,
    commission_per_oz=0.0,
    swap_long_per_oz=0.40,
    swap_short_per_oz=0.10,
    latency_seconds=2.0,
    tp_trade_through=0.10,
)
T0 = datetime(2026, 12, 1, 14, 0, tzinfo=UTC)  # a Tuesday, 09:00 New York


def bar(i, o, h, lo, c, step=5):
    return engine.Bar(T0 + timedelta(minutes=step * i), o, h, lo, c)


def test_order_never_fills_on_a_price_seen_before_it_arrives():
    obs = [
        engine.Obs(T0, 2000.0),
        engine.Obs(T0 + timedelta(seconds=1), 2001.0),
        engine.Obs(T0 + timedelta(seconds=30), 2002.0),
    ]
    o = engine.first_obs_after(obs, T0, C)
    assert o.mid == 2002.0  # 2 s latency: the prices at T0 and T0+1 s are too early
    assert engine.first_obs_after(obs, T0 + timedelta(minutes=1), C) is None


def test_buys_pay_the_ask_and_sells_receive_the_bid_plus_slippage():
    o = engine.Obs(T0, 2000.0)
    buy, sell = engine.market_fill("buy", o, C), engine.market_fill("sell", o, C)
    assert buy.price == pytest.approx(2000.30)  # mid + half spread + slippage
    assert sell.price == pytest.approx(1999.70)
    assert buy.spread_cost == pytest.approx(0.20) and buy.slippage == 0.10
    real = engine.Obs(T0, 2000.0, bid=1999.5, ask=2000.5)  # a real quote's own spread wins
    assert engine.market_fill("buy", real, C).price == pytest.approx(2000.60)


def test_target_needs_trading_through_not_a_touch():
    # Long, target 2010: the bid must reach 2010.10. A high of 2010.20 is a bid of 2010.00: only a touch.
    touch = [bar(0, 2001, 2010.20, 2000.5, 2005)]
    assert engine.evaluate("long", 1990, 2010, T0, T0 + timedelta(days=3), touch, C) is None
    through = touch + [bar(1, 2005, 2010.31, 2004, 2009)]
    ex = engine.evaluate("long", 1990, 2010, T0, T0 + timedelta(days=3), through, C)
    assert (ex.reason, ex.price, ex.ts) == ("target", 2010, through[1].ts)


def test_price_gaps_through_a_paper_stop_loss():
    """Required scenario: the bar opens well below the stop. The fill is the open (less slippage), not the stop."""
    bars = [bar(0, 2001, 2003, 1996, 1997), bar(1, 1985, 1987, 1980, 1984)]
    ex = engine.evaluate("long", 1995, 2020, T0, T0 + timedelta(days=3), bars, C)
    assert ex.reason == "gap_stop"
    assert ex.price == pytest.approx(1985 - 0.20 - 0.10)  # the bid at the open, less slippage
    assert ex.price < 1995 - 9
    # Short side: gap up through the stop.
    bars = [bar(0, 2000, 2003, 1999, 2001), bar(1, 2015, 2016, 2012, 2014)]
    ex = engine.evaluate("short", 2005, 1980, T0, T0 + timedelta(days=3), bars, C)
    assert ex.reason == "gap_stop" and ex.price == pytest.approx(2015 + 0.20 + 0.10)


def test_stop_without_a_gap_fills_at_the_stop_less_slippage():
    bars = [bar(0, 2001, 2002, 1994, 1996)]
    ex = engine.evaluate("long", 1995, 2020, T0, T0 + timedelta(days=3), bars, C)
    assert ex.reason == "stop" and ex.price == pytest.approx(1994.90)


def test_bar_hitting_both_stop_and_target_counts_as_the_stop():
    bars = [bar(0, 2000, 2030, 1980, 2000)]
    ex = engine.evaluate("long", 1995, 2020, T0, T0 + timedelta(days=3), bars, C)
    assert ex.reason == "stop"
    ex = engine.evaluate("short", 2005, 1985, T0, T0 + timedelta(days=3), bars, C)
    assert ex.reason == "stop"


def test_bars_before_the_fill_are_ignored():
    bars = [bar(0, 2000, 2000, 1980, 1990), bar(1, 2000, 2001, 1999, 2000)]
    # Filled mid-way through bar 0: its low happened (or not) before the fill and must not stop us out.
    opened = T0 + timedelta(minutes=2)
    assert engine.evaluate("long", 1995, 2020, opened, opened + timedelta(days=3), bars, C) is None


def test_time_exit_at_the_first_bar_after_the_holding_limit():
    bars = [bar(i, 2000, 2001, 1999, 2000) for i in range(5)]
    ex = engine.evaluate("long", 1990, 2020, T0, T0 + timedelta(minutes=12), bars, C)
    assert ex.reason == "time" and ex.ts == bars[3].ts and ex.price == pytest.approx(1999.70)


def test_short_target():
    bars = [bar(0, 2000, 2001, 1989.69, 1990)]  # the ask low is 1989.89: through 1990 by 0.11
    ex = engine.evaluate("short", 2010, 1990, T0, T0 + timedelta(days=3), bars, C)
    assert ex.reason == "target" and ex.price == 1990


def test_rollovers_count_wednesday_triple_and_skip_weekends():
    ny = engine.NEW_YORK
    mon = datetime(2026, 11, 30, 12, 0, tzinfo=ny)
    assert engine.rollovers(mon, mon + timedelta(hours=4)) == 0  # before 17:00
    assert engine.rollovers(mon, mon + timedelta(hours=6)) == 1  # Monday 17:00
    assert engine.rollovers(mon, mon + timedelta(days=2, hours=6)) == 1 + 1 + 3  # Mon, Tue, Wed (x3)
    fri = datetime(2026, 12, 4, 12, 0, tzinfo=ny)
    assert engine.rollovers(fri, fri + timedelta(days=3)) == 1  # Friday only; no weekend rollovers


def test_size_risks_the_configured_share_of_equity():
    qty, why = engine.size(10_000, 2000, 1990, 1.0, 10, 0.01, C)
    # 1% of 10,000 = 100 USD over (10 + 0.20 + 0.10) per oz = 9.70 oz
    assert (qty, why) == (9.70, None)
    qty, why = engine.size(10_000, 2000, 1999.9, 1.0, 10, 0.01, C)  # tight stop: capped by leverage
    assert qty == 50.0 and why == "capped by the leverage limit"
    qty, why = engine.size(10, 2000, 1900, 1.0, 10, 0.01, C)
    assert qty == 0.0 and "below the minimum" in why


def test_pnl_breaks_out_costs():
    p = engine.pnl("long", 2.0, 2000.30, 2009.70, 2000.0, 2010.0, 1, C)
    assert p["gross_pnl"] == pytest.approx(20.0)  # mid to mid
    assert p["execution_cost"] == pytest.approx(1.2)  # 0.30 per oz per leg, 2 oz
    assert p["swap"] == pytest.approx(0.8)
    assert p["net_pnl"] == pytest.approx(20.0 - 1.2 - 0.8)
    s = engine.pnl("short", 1.0, 1999.70, 1990.30, 2000.0, 1990.0, 0, C)
    assert s["net_pnl"] == pytest.approx(9.40)


def test_metrics():
    closed = [
        {
            "closed_at": "2026-12-01T10:00:00+00:00",
            "net_pnl": 100.0,
            "gross_pnl": 110.0,
            "r_multiple": 1.0,
            "planned_rr": 2.0,
            "execution_cost": 8.0,
            "commission": 0.0,
            "swap": 2.0,
            "exit_reason": "target",
        },
        {
            "closed_at": "2026-12-01T12:00:00+00:00",
            "net_pnl": -50.0,
            "gross_pnl": -45.0,
            "r_multiple": -0.5,
            "planned_rr": 2.0,
            "execution_cost": 5.0,
            "commission": 0.0,
            "swap": 0.0,
            "exit_reason": "stop",
        },
        {
            "closed_at": "2026-12-01T14:00:00+00:00",
            "net_pnl": -100.0,
            "gross_pnl": -95.0,
            "r_multiple": -1.0,
            "planned_rr": 1.5,
            "execution_cost": 5.0,
            "commission": 0.0,
            "swap": 0.0,
            "exit_reason": "gap_stop",
        },
    ]
    s = metrics.summary(closed)
    assert s["trades"] == 3 and s["wins"] == 1 and s["win_rate_pct"] == 33.3
    assert s["profit_factor"] == round(100 / 150, 2)
    assert s["net_pnl"] == -50.0 and s["costs"]["execution"] == 18.0
    assert s["exit_reasons"] == {"target": 1, "stop": 1, "gap_stop": 1}
    curve = metrics.equity_curve(10_000, "2026-12-01T00:00:00+00:00", closed)
    assert [p["equity"] for p in curve] == [10_000, 10_100, 10_050, 9_950]
    dd = metrics.drawdown(curve)
    assert dd["max_usd"] == 150 and dd["max_pct"] == round(150 / 10_100 * 100, 2)
    assert metrics.summary([])["win_rate_pct"] is None
    assert metrics.summary(closed[:1])["profit_factor"] is None  # no losses: not infinity
