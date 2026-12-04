"""How a judgement is scored against the market (pure: no database, no clock).

* **The no-move band** is half the average hourly range (high - low of the H1 bars) over the 24 hours
  before the judgement. It scales with volatility: a quiet market needs a smaller move to count.
* **What the market did**: the move from the price when the judgement was made to the price at the end of
  its horizon is "up" if larger than the band, "down" if smaller than minus the band, otherwise "flat".
* **Right or wrong**: bullish is right on "up", bearish on "down", neutral on "flat".
* **Path** (team proposals with a stop and target only): which of the two the price reached first
  between the judgement and the check, on mid prices. A bar that reaches both counts as the stop.
"""

from dataclasses import dataclass
from datetime import datetime

MIN_H1_BARS = 6


@dataclass(frozen=True)
class Bar:
    ts: datetime
    open: float
    high: float
    low: float
    close: float


def band(h1: list[Bar]) -> float | None:
    if len(h1) < MIN_H1_BARS:
        return None
    return round(sum(b.high - b.low for b in h1) / len(h1) / 2, 4)


def realized(move: float, band_: float) -> str:
    return "up" if move > band_ else "down" if move < -band_ else "flat"


def is_correct(direction: str, what: str) -> bool:
    return {"bullish": "up", "bearish": "down", "neutral": "flat"}[direction] == what


def path(side: str, stop: float, target: float | None, bars: list[Bar]) -> str:
    """'stop', 'target' or 'neither': which level the price reached first."""
    for b in sorted(bars, key=lambda b: b.ts):
        if side == "long":
            if b.low <= stop:
                return "stop"
            if target is not None and b.high >= target:
                return "target"
        else:
            if b.high >= stop:
                return "stop"
            if target is not None and b.low <= target:
                return "target"
    return "neither"


def brier(rows: list[tuple[int | None, bool]]) -> float | None:
    """Mean squared gap between stated confidence (as a probability) and the outcome (1 right, 0 wrong)."""
    pts = [((c or 50) / 100, 1.0 if ok else 0.0) for c, ok in rows]
    return round(sum((p - y) ** 2 for p, y in pts) / len(pts), 4) if pts else None


def calibration_bins(rows: list[tuple[int | None, bool]]) -> list[dict]:
    """Hit rate by stated confidence: 0-49, 50-59, 60-69, 70-79, 80-100."""
    edges = [(0, 49), (50, 59), (60, 69), (70, 79), (80, 100)]
    out = []
    for lo, hi in edges:
        sel = [ok for c, ok in rows if c is not None and lo <= c <= hi]
        out.append(
            {
                "range": f"{lo}-{hi}",
                "n": len(sel),
                "hit_rate_pct": round(sum(sel) / len(sel) * 100, 1) if sel else None,
            }
        )
    return out
