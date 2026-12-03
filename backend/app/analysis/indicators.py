"""Pure indicator and pattern functions over price lists. No I/O, no randomness.

Conventions: inputs are oldest-first. Functions return None (or an empty list) when there is not enough
history, never a guessed value.
"""

import math
from dataclasses import dataclass
from itertools import pairwise


@dataclass(frozen=True)
class Bar:
    ts: str
    open: float
    high: float
    low: float
    close: float


def bars_from(candles: list[dict], completed_only: bool = True) -> list[Bar]:
    return [
        Bar(c["ts"], c["open"], c["high"], c["low"], c["close"])
        for c in candles
        if c.get("complete", True) or not completed_only
    ]


# ---------- averages and oscillators ----------


def sma(xs: list[float], n: int) -> float | None:
    return sum(xs[-n:]) / n if len(xs) >= n else None


def ema_series(xs: list[float], n: int) -> list[float]:
    """EMA seeded with the SMA of the first n values. Empty if fewer than n values."""
    if len(xs) < n:
        return []
    k = 2 / (n + 1)
    out = [sum(xs[:n]) / n]
    for x in xs[n:]:
        out.append(x * k + out[-1] * (1 - k))
    return out


def ema(xs: list[float], n: int) -> float | None:
    s = ema_series(xs, n)
    return s[-1] if s else None


def rsi(xs: list[float], n: int = 14) -> float | None:
    """Wilder's RSI."""
    if len(xs) < n + 1:
        return None
    deltas = [b - a for a, b in pairwise(xs)]
    gain = sum(max(d, 0) for d in deltas[:n]) / n
    loss = sum(max(-d, 0) for d in deltas[:n]) / n
    for d in deltas[n:]:
        gain = (gain * (n - 1) + max(d, 0)) / n
        loss = (loss * (n - 1) + max(-d, 0)) / n
    if loss == 0:
        return 100.0
    return 100 - 100 / (1 + gain / loss)


def macd(xs: list[float], fast: int = 12, slow: int = 26, signal: int = 9) -> dict | None:
    if len(xs) < slow + signal:
        return None
    ef, es = ema_series(xs, fast), ema_series(xs, slow)
    line = [f - s for f, s in zip(ef[slow - fast :], es, strict=True)]
    sig = ema_series(line, signal)
    hist = line[-1] - sig[-1]
    prev_hist = line[-2] - sig[-2] if len(sig) >= 2 else None
    return {"macd": line[-1], "signal": sig[-1], "histogram": hist, "prev_histogram": prev_hist}


def true_ranges(bars: list[Bar]) -> list[float]:
    return [max(b.high - b.low, abs(b.high - p.close), abs(b.low - p.close)) for p, b in pairwise(bars)]


def atr(bars: list[Bar], n: int = 14) -> float | None:
    """Wilder's ATR."""
    tr = true_ranges(bars)
    if len(tr) < n:
        return None
    a = sum(tr[:n]) / n
    for t in tr[n:]:
        a = (a * (n - 1) + t) / n
    return a


def atr_percentile(bars: list[Bar], n: int = 14, lookback: int = 100) -> float | None:
    """Where the latest true range sits in the last `lookback` true ranges (0-100)."""
    tr = true_ranges(bars)[-lookback:]
    if len(tr) < max(n, 20):
        return None
    last = sum(tr[-n:]) / n
    windows = [sum(tr[i - n : i]) / n for i in range(n, len(tr) + 1)]
    return 100 * sum(w <= last for w in windows) / len(windows)


# ---------- structure ----------


def swings(bars: list[Bar], k: int = 2) -> list[dict]:
    """Fractal swing points: a high (low) greater (lower) than the k bars either side."""
    out = []
    for i in range(k, len(bars) - k):
        win = bars[i - k : i + k + 1]
        if bars[i].high == max(b.high for b in win) and all(
            bars[i].high > b.high for j, b in enumerate(win) if j != k
        ):
            out.append({"kind": "high", "price": bars[i].high, "ts": bars[i].ts, "index": i})
        if bars[i].low == min(b.low for b in win) and all(
            bars[i].low < b.low for j, b in enumerate(win) if j != k
        ):
            out.append({"kind": "low", "price": bars[i].low, "ts": bars[i].ts, "index": i})
    return out


def structure(bars: list[Bar], k: int = 2) -> dict:
    """Trend from the last two swing highs and lows: HH+HL up, LH+LL down, otherwise range."""
    sw = swings(bars, k)
    highs = [s for s in sw if s["kind"] == "high"][-2:]
    lows = [s for s in sw if s["kind"] == "low"][-2:]
    if len(highs) < 2 or len(lows) < 2:
        return {"trend": "undetermined", "last_highs": highs, "last_lows": lows}
    hh = highs[1]["price"] > highs[0]["price"]
    hl = lows[1]["price"] > lows[0]["price"]
    trend = "up" if hh and hl else "down" if not hh and not hl else "range"
    return {
        "trend": trend,
        "higher_high": hh,
        "higher_low": hl,
        "last_highs": highs,
        "last_lows": lows,
    }


def levels(bars: list[Bar], price: float, tolerance: float, k: int = 2, limit: int = 3) -> dict:
    """Nearest swing-based support below and resistance above, clustering swings within `tolerance`."""
    pts = sorted(s["price"] for s in swings(bars, k))
    clusters: list[list[float]] = []
    for p in pts:
        if clusters and p - clusters[-1][-1] <= tolerance:
            clusters[-1].append(p)
        else:
            clusters.append([p])
    lv = [{"price": sum(c) / len(c), "touches": len(c)} for c in clusters]
    sup = sorted((x for x in lv if x["price"] < price), key=lambda x: -x["price"])[:limit]
    res = sorted((x for x in lv if x["price"] > price), key=lambda x: x["price"])[:limit]
    return {"support": sup, "resistance": res}


def fibonacci(bars: list[Bar]) -> dict | None:
    """Retracement levels of the range between the highest high and lowest low of `bars`."""
    if len(bars) < 2:
        return None
    hi_i = max(range(len(bars)), key=lambda i: bars[i].high)
    lo_i = min(range(len(bars)), key=lambda i: bars[i].low)
    hi, lo = bars[hi_i].high, bars[lo_i].low
    up = lo_i < hi_i  # swing from low to high: retracements measured down from the high
    rng = hi - lo
    ratios = (0.236, 0.382, 0.5, 0.618, 0.786)
    lv = {str(r): (hi - r * rng if up else lo + r * rng) for r in ratios}
    return {"swing": "up" if up else "down", "high": hi, "low": lo, "levels": lv}


def candle_pattern(bars: list[Bar]) -> str | None:
    """Pattern of the last completed bar (with the one before it)."""
    if len(bars) < 2:
        return None
    p, b = bars[-2], bars[-1]
    body, rng = abs(b.close - b.open), b.high - b.low
    if rng == 0:
        return None
    upper, lower = b.high - max(b.open, b.close), min(b.open, b.close) - b.low
    if b.close > b.open and p.close < p.open and b.close >= p.open and b.open <= p.close:
        return "bullish_engulfing"
    if b.close < b.open and p.close > p.open and b.open >= p.close and b.close <= p.open:
        return "bearish_engulfing"
    if body / rng < 0.1:
        return "doji"
    if lower >= 2 * body and upper <= body:
        return "hammer"
    if upper >= 2 * body and lower <= body:
        return "shooting_star"
    if b.high < p.high and b.low > p.low:
        return "inside_bar"
    return None


def breakout(bars: list[Bar], lookback: int = 20) -> dict | None:
    """Breakout or failed breakout of the prior `lookback`-bar range by the last completed bar."""
    if len(bars) < lookback + 1:
        return None
    prior, b = bars[-lookback - 1 : -1], bars[-1]
    hi, lo = max(x.high for x in prior), min(x.low for x in prior)
    if b.close > hi:
        kind = "breakout_up"
    elif b.close < lo:
        kind = "breakout_down"
    elif b.high > hi:
        kind = "false_breakout_up"
    elif b.low < lo:
        kind = "false_breakout_down"
    else:
        kind = "inside_range"
    return {"kind": kind, "range_high": hi, "range_low": lo, "lookback": lookback}


# ---------- liquidity (all inferred from price alone: estimates) ----------


def equal_levels(bars: list[Bar], tolerance: float, k: int = 2) -> dict:
    sw = swings(bars, k)
    out: dict = {"equal_highs": [], "equal_lows": []}
    for kind, key in (("high", "equal_highs"), ("low", "equal_lows")):
        pts = [s for s in sw if s["kind"] == kind]
        for a, b in pairwise(pts):
            if abs(a["price"] - b["price"]) <= tolerance:
                out[key].append({"price": (a["price"] + b["price"]) / 2, "ts": [a["ts"], b["ts"]]})
    return out


def sweep(bars: list[Bar], k: int = 2) -> dict | None:
    """Last bar traded beyond the most recent swing point but closed back inside it."""
    if len(bars) < 2 * k + 3:
        return None
    sw = swings(bars[:-1], k)
    b = bars[-1]
    last_high = next((s for s in reversed(sw) if s["kind"] == "high"), None)
    last_low = next((s for s in reversed(sw) if s["kind"] == "low"), None)
    if last_high and b.high > last_high["price"] and b.close < last_high["price"]:
        return {"kind": "sweep_of_high", "level": last_high["price"], "swing_ts": last_high["ts"]}
    if last_low and b.low < last_low["price"] and b.close > last_low["price"]:
        return {"kind": "sweep_of_low", "level": last_low["price"], "swing_ts": last_low["ts"]}
    return None


def fair_value_gaps(bars: list[Bar], lookback: int = 50, limit: int = 3) -> list[dict]:
    """Three-bar imbalances not yet filled by later prices. Most recent first."""
    out = []
    start = max(2, len(bars) - lookback)
    for i in range(start, len(bars)):
        a, c = bars[i - 2], bars[i]
        later = bars[i + 1 :]
        if c.low > a.high:  # bullish gap between a.high and c.low
            lo, hi = a.high, c.low
            if not any(x.low <= lo for x in later):
                out.append({"kind": "bullish", "low": lo, "high": hi, "ts": bars[i - 1].ts})
        elif c.high < a.low:
            lo, hi = c.high, a.low
            if not any(x.high >= hi for x in later):
                out.append({"kind": "bearish", "low": lo, "high": hi, "ts": bars[i - 1].ts})
    return list(reversed(out))[:limit]


def displacement(
    bars: list[Bar], atr_value: float | None, lookback: int = 20, mult: float = 1.5
) -> list[dict]:
    """Bars whose body exceeds `mult` x ATR, with the last opposite-coloured bar before each
    (a simple 'order block' estimate). Most recent first."""
    if not atr_value:
        return []
    out = []
    for i in range(max(1, len(bars) - lookback), len(bars)):
        b = bars[i]
        if abs(b.close - b.open) < mult * atr_value:
            continue
        up = b.close > b.open
        ob = next(
            (bars[j] for j in range(i - 1, max(-1, i - 6), -1) if (bars[j].close < bars[j].open) == up),
            None,
        )
        out.append(
            {
                "direction": "up" if up else "down",
                "ts": b.ts,
                "body": abs(b.close - b.open),
                "order_block": {"low": ob.low, "high": ob.high, "ts": ob.ts} if ob else None,
            }
        )
    return list(reversed(out))[:3]


# ---------- statistics ----------


def log_returns(xs: list[float]) -> list[float]:
    return [math.log(b / a) for a, b in pairwise(xs) if a > 0 and b > 0]


def stdev(xs: list[float]) -> float | None:
    if len(xs) < 2:
        return None
    m = sum(xs) / len(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def realised_vol(closes: list[float], n: int, periods_per_year: int = 252) -> float | None:
    r = log_returns(closes[-n - 1 :])
    sd = stdev(r) if len(r) == n else None
    return sd * math.sqrt(periods_per_year) * 100 if sd is not None else None


def zscore(closes: list[float], n: int = 20) -> float | None:
    if len(closes) < n:
        return None
    w = closes[-n:]
    sd = stdev(w)
    return (closes[-1] - sum(w) / n) / sd if sd else None


def correlation(xs: list[float], ys: list[float]) -> float | None:
    n = min(len(xs), len(ys))
    if n < 10:
        return None
    xs, ys = xs[-n:], ys[-n:]
    mx, my = sum(xs) / n, sum(ys) / n
    cov = sum((a - mx) * (b - my) for a, b in zip(xs, ys, strict=True))
    vx = sum((a - mx) ** 2 for a in xs)
    vy = sum((b - my) ** 2 for b in ys)
    return cov / math.sqrt(vx * vy) if vx and vy else None


def forward_returns_after(closes: list[float], signal: list[bool], horizon: int) -> dict | None:
    """Forward `horizon`-bar returns (%) after each bar where `signal` is true (non-overlapping).
    Reports a t-statistic and labels the finding a hypothesis unless n >= 30 and |t| >= 2."""
    rets, i = [], 0
    while i < len(closes) - horizon:
        if signal[i]:
            rets.append((closes[i + horizon] / closes[i] - 1) * 100)
            i += horizon
        else:
            i += 1
    if not rets:
        return None
    n, mean = len(rets), sum(rets) / len(rets)
    sd = stdev(rets)
    t = mean / (sd / math.sqrt(n)) if sd else None
    return {
        "n": n,
        "mean_pct": mean,
        "hit_rate_up": sum(r > 0 for r in rets) / n,
        "t_stat": t,
        "status": "statistically_supported" if n >= 30 and t is not None and abs(t) >= 2 else "hypothesis",
    }
