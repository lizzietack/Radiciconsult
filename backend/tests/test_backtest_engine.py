"""The rules backtest (pure). Prices are invented to exercise each rule; nothing here says how any rule
performs on real gold prices."""

import itertools
import math
from datetime import UTC, datetime, timedelta

from app.analysis import indicators as ind
from app.backtest import engine as bt
from app.paper import engine as pe

C = pe.Costs(
    spread=0.40,
    slippage=0.10,
    commission_per_oz=0.0,
    swap_long_per_oz=0.40,
    swap_short_per_oz=0.10,
    latency_seconds=2.0,
    tp_trade_through=0.10,
)
T0 = datetime(2026, 1, 5, 0, 0, tzinfo=UTC)  # a Monday


def series(n_h1: int, seed: float = 0.0) -> list[pe.Bar]:
    """Waves on a drift, so swings, trends and levels all appear."""
    out, px = [], 2000.0
    for i in range(n_h1):
        o = px
        px = 2000 + 0.05 * i + 40 * math.sin(i / 37 + seed) + 12 * math.sin(i / 7.3)
        hi, lo = max(o, px) + 1.5, min(o, px) - 1.5
        out.append(pe.Bar(T0 + timedelta(hours=i), o, hi, lo, px))
    return out


def to_h4(h1: list[pe.Bar]) -> tuple[list[ind.Bar], list[datetime]]:
    bars, ts = [], []
    for k in range(0, len(h1) - 3, 4):
        g = h1[k : k + 4]
        bars.append(
            ind.Bar(
                g[0].ts.isoformat(), g[0].open, max(b.high for b in g), min(b.low for b in g), g[-1].close
            )
        )
        ts.append(g[0].ts)
    return bars, ts


def params(**kw) -> bt.Params:
    base = {
        "signal": "h4_structure",
        "start": T0 + timedelta(hours=4 * bt.WINDOW),
        "end": T0 + timedelta(days=400),
        "starting_balance": 10_000.0,
        "risk_per_trade_pct": 1.0,
        "stop_atr_multiple": 1.5,
        "min_rr": 1.0,
        "event_blackout_hours": 2.0,
        "extreme_vol_percentile": 95,
        "max_hold_hours": 72,
        "max_leverage": 10,
        "min_qty": 0.01,
        "order_ttl_minutes": 30,
        "costs": C,
    }
    return bt.Params(**(base | kw))


H1 = series(4 * 1200)
H4, H4_TS = to_h4(H1)


def test_trades_happen_and_every_fill_is_the_next_bar_open_plus_costs():
    r = bt.run(H4, H4_TS, H1, [], params())
    assert r.trades, r.counts
    for t in r.trades:
        bar = next(b for b in H1 if b.ts == t["opened_at"])
        assert t["opened_at"] == t["decided_at"]  # the H1 bar that opens when the H4 bar closes
        half = C.spread / 2 + C.slippage
        assert t["entry_price"] == round(bar.open + (half if t["side"] == "long" else -half), 2)
        assert t["closed_at"] >= t["opened_at"]


def test_no_look_ahead_changing_the_future_does_not_change_the_past():
    cut = T0 + timedelta(hours=4 * 900)
    future = [
        b if b.ts < cut else pe.Bar(b.ts, b.open * 1.3, b.high * 1.3, b.low * 1.3, b.close * 1.3) for b in H1
    ]
    h4b, h4t = to_h4(future)
    a = bt.run(H4, H4_TS, H1, [], params())
    b = bt.run(h4b, h4t, future, [], params())
    done_a = [t for t in a.trades if t["closed_at"] < cut]
    done_b = [t for t in b.trades if t["closed_at"] < cut]
    assert done_a and done_a == done_b


def test_a_high_minimum_reward_risk_vetoes_everything():
    r = bt.run(H4, H4_TS, H1, [], params(min_rr=50))
    assert r.trades == []
    assert r.counts["vetoed"] == r.counts["long signals"] + r.counts["short signals"]
    assert set(r.vetoes) <= {"reward:risk below the minimum", "no target level", "extreme volatility"}


def test_event_blackout_uses_the_stored_event_times():
    base = bt.run(H4, H4_TS, H1, [], params())
    t = base.trades[0]["decided_at"]
    blocked = bt.run(H4, H4_TS, H1, [t + timedelta(hours=1)], params(end=t))
    assert blocked.vetoes.get("event blackout") == 1
    assert all(x["decided_at"] != t for x in blocked.trades)


def test_hours_to_next_event_matches_the_live_window():
    t = T0
    ev = [t - timedelta(hours=2), t - timedelta(minutes=30), t + timedelta(hours=5)]
    assert bt.hours_to_next_event(ev, t) == -0.5
    assert bt.hours_to_next_event([t + timedelta(days=8)], t) is None


def test_stop_and_target_in_the_same_bar_counts_as_the_stop():
    p = params()
    ex = pe.evaluate(
        "long", 1990, 2010, T0, T0 + timedelta(days=3), [pe.Bar(T0, 2000, 2020, 1980, 2000)], p.costs
    )
    assert ex.reason == "stop"


def test_one_position_at_a_time_and_balance_follows_net_pnl():
    r = bt.run(H4, H4_TS, H1, [], params())
    trades = sorted(r.trades, key=lambda t: t["opened_at"])
    for a, b in itertools.pairwise(trades):
        assert b["opened_at"] >= a["closed_at"]
    assert (
        round(10_000 + sum(t["net_pnl"] for t in trades), 2) == trades[-1]["balance_after"] or r.open_at_end
    )


def test_report_shapes_and_ema_signal():
    p = params(signal="ema_trend")
    r = bt.run(H4, H4_TS, H1, [], p)
    rep = bt.report(r, p, H1)
    assert rep["summary"]["trades"] == len(r.trades)
    assert rep["equity_curve"][0]["equity"] == 10_000
    assert rep["buy_and_hold"]["change_pct"] is not None
    assert rep["counts"]["decisions"] > 0


def test_every_trade_pays_its_costs():
    r = bt.run(H4, H4_TS, H1, [], params())
    for t in r.trades:
        assert t["execution_cost"] > 0  # spread and slippage on both legs
        assert abs(t["gross_pnl"] - t["execution_cost"] - t["commission"] - t["swap"] - t["net_pnl"]) <= 0.011
