"""Indicator maths against values worked out by hand (or in closed form)."""

import math

import pytest

from app.analysis import indicators as ind
from app.analysis.indicators import Bar


def B(o, h, l, c, i=0):
    return Bar(f"2026-01-{i + 1:02d}T00:00:00+00:00", o, h, l, c)


def series(closes, spread=1.0):
    out, prev = [], closes[0]
    for i, c in enumerate(closes):
        out.append(B(prev, max(prev, c) + spread, min(prev, c) - spread, c, i % 28))
        prev = c
    return out


def test_sma_ema():
    xs = [1, 2, 3, 4, 5]
    assert ind.sma(xs, 5) == 3 and ind.sma(xs, 6) is None
    # EMA(3): seed SMA(1,2,3)=2, k=0.5 -> 3, then 4
    assert ind.ema(xs, 3) == pytest.approx(4.0)
    assert ind.ema([1, 2], 3) is None


def test_rsi_extremes_and_known_value():
    assert ind.rsi(list(range(1, 20))) == 100.0  # only gains
    assert ind.rsi(list(range(20, 1, -1))) == pytest.approx(0.0)
    # alternating +1/-1 over 14 deltas: avg gain == avg loss -> 50
    xs = [10 + (i % 2) for i in range(15)]
    assert ind.rsi(xs) == pytest.approx(50.0)
    assert ind.rsi([1, 2, 3]) is None


def test_macd_sign_follows_trend():
    up = [100 + i for i in range(60)]
    m = ind.macd(up)
    assert m["macd"] > 0 and m["signal"] > 0
    assert ind.macd(up[:30]) is None


def test_atr_constant_range():
    bars = [B(10, 12, 8, 10, i) for i in range(20)]  # every true range is 4
    assert ind.atr(bars) == pytest.approx(4.0)
    assert ind.atr(bars[:10]) is None


def line(closes):
    """Bars whose open/high/low/close all equal the close, so each swing point is unambiguous."""
    return [B(c, c, c, c, i % 28) for i, c in enumerate(closes)]


def test_swings_structure_levels():
    closes = [10, 12, 15, 12, 10, 13, 17, 13, 11, 14, 19, 14, 12]
    bars = line(closes)
    sw = ind.swings(bars)
    highs = [s["price"] for s in sw if s["kind"] == "high"]
    lows = [s["price"] for s in sw if s["kind"] == "low"]
    assert highs == [15, 17, 19] and lows == [10, 11]
    st = ind.structure(bars)
    assert st["trend"] == "up" and st["higher_high"] and st["higher_low"]
    lv = ind.levels(bars, 16, tolerance=0.1)
    assert lv["support"][0]["price"] == 15 and lv["resistance"][0]["price"] == 17


def test_fibonacci_up_swing():
    bars = [B(100, 101, 100, 100, 0), B(100, 200, 150, 190, 1)]
    f = ind.fibonacci(bars)
    assert f["swing"] == "up" and f["levels"]["0.5"] == 150 and f["levels"]["0.618"] == pytest.approx(138.2)


@pytest.mark.parametrize(
    ("prev", "last", "name"),
    [
        ((10, 10.5, 8.5, 9), (8.8, 11, 8.7, 10.5), "bullish_engulfing"),
        ((9, 10.5, 8.5, 10), (10.2, 10.4, 8.4, 8.8), "bearish_engulfing"),
        ((9, 11, 8, 10), (10, 11, 9, 10.02), "doji"),
        ((9, 11, 8, 10), (10, 10.6, 7, 10.5), "hammer"),
        ((9, 11, 8, 10), (10, 13, 9.9, 9.5), "shooting_star"),
    ],
)
def test_candle_patterns(prev, last, name):
    assert ind.candle_pattern([B(*prev, 0), B(*last, 1)]) == name


def test_breakouts():
    base = [B(10, 11, 9, 10, i) for i in range(20)]
    assert ind.breakout([*base, B(10, 12, 10, 11.5, 21)])["kind"] == "breakout_up"
    assert ind.breakout([*base, B(10, 12, 9.5, 10.5, 21)])["kind"] == "false_breakout_up"
    assert ind.breakout([*base, B(10, 10.5, 8, 8.5, 21)])["kind"] == "breakout_down"
    assert ind.breakout([*base, B(10, 10.5, 9.5, 10, 21)])["kind"] == "inside_range"


def test_fvg_and_fill():
    bars = [B(10, 11, 9, 10.5, 0), B(10.5, 14, 10.5, 13.8, 1), B(13.8, 15, 12, 14.5, 2)]
    (g,) = ind.fair_value_gaps(bars)
    assert g["kind"] == "bullish" and (g["low"], g["high"]) == (11, 12)
    assert ind.fair_value_gaps([*bars, B(14, 14.2, 10.8, 11, 3)]) == []  # later low filled it


def test_sweep_of_high():
    closes = [10, 11, 13, 11, 10, 10.5, 11]
    bars = line(closes)
    swept = [*bars, B(11, 13.5, 10.8, 12.5, 7)]
    assert ind.sweep(swept)["kind"] == "sweep_of_high"


def test_equal_highs():
    closes = [10, 12, 15, 12, 10, 12, 15.05, 12, 10]
    eq = ind.equal_levels(line(closes), tolerance=0.1)
    assert len(eq["equal_highs"]) == 1


def test_displacement_and_order_block():
    bars = [B(10, 10.2, 9.8, 10, i) for i in range(16)]
    bars += [B(10, 10.1, 9.6, 9.7, 16), B(9.7, 14, 9.7, 13.9, 17)]
    a = ind.atr(bars)
    (d,) = ind.displacement(bars, a)
    assert d["direction"] == "up" and d["order_block"]["low"] == 9.6


def test_stats():
    assert ind.correlation(
        [1, 2, 3, 4, 5, 6, 7, 8, 9, 10], [2, 4, 6, 8, 10, 12, 14, 16, 18, 20]
    ) == pytest.approx(1)
    assert ind.correlation([1, 2], [1, 2]) is None
    closes = [100 * math.exp(0.01 * (i % 2)) for i in range(30)]  # alternating +-1% log returns
    v = ind.realised_vol(closes, 20)
    assert v == pytest.approx(0.01 * math.sqrt(20 / 19) * math.sqrt(252) * 100, rel=1e-6)
    assert ind.zscore([1.0] * 20) is None  # zero dispersion


def test_forward_returns_labels_small_samples_as_hypothesis():
    closes = [100 + i for i in range(40)]
    sig = [i % 10 == 0 for i in range(40)]
    st = ind.forward_returns_after(closes, sig, 5)
    assert st["n"] == 4 and st["hit_rate_up"] == 1 and st["status"] == "hypothesis"
    assert ind.forward_returns_after(closes, [False] * 40, 5) is None
