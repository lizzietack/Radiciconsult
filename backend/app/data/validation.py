"""Data validation: freshness, timestamp consistency, missing values, duplicates, gaps,
provider discrepancies and instrument identity. Pure functions, no I/O.
"""

import itertools
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal

from app.data import instruments
from app.data.market_hours import bar_overlaps_open, is_open
from app.data.timeframes import duration
from app.data.types import Candle, NewsRecord, Quote, ValidationStatus

FUTURE_SKEW = timedelta(minutes=2)


@dataclass
class Report:
    status: ValidationStatus = ValidationStatus.VALID
    issues: list[dict] = field(default_factory=list)

    def warn(self, code: str, **detail) -> None:
        self.issues.append({"severity": "warning", "code": code, **detail})
        if self.status == ValidationStatus.VALID:
            self.status = ValidationStatus.WARNING

    def reject(self, code: str, **detail) -> None:
        self.issues.append({"severity": "error", "code": code, **detail})
        self.status = ValidationStatus.REJECTED

    def as_dict(self) -> dict:
        return {"status": self.status.value, "issues": self.issues}


# ---------- single records ----------


def validate_candle(c: Candle, now: datetime) -> Report:
    r = Report()
    instruments.get(c.instrument)  # raises for unknown instruments
    tf = duration(c.timeframe)
    if c.ts.tzinfo is None:
        r.reject("naive_timestamp")
        return r
    if c.ts > now + FUTURE_SKEW:
        r.reject("future_timestamp", ts=c.ts.isoformat())
    if any(v is None for v in (c.open, c.high, c.low, c.close)):
        r.reject("missing_value")
        return r
    if min(c.open, c.high, c.low, c.close) <= 0:
        r.reject("non_positive_price")
    if c.high < max(c.open, c.close) or c.low > min(c.open, c.close) or c.high < c.low:
        r.reject("ohlc_inconsistent", o=str(c.open), h=str(c.high), l=str(c.low), c=str(c.close))
    if c.timeframe != "W1" and tf < timedelta(days=1):
        secs = int(c.ts.timestamp())
        if secs % int(tf.total_seconds()) != 0:
            r.reject("misaligned_timestamp", ts=c.ts.isoformat())
    elif c.timeframe in ("D1", "W1") and (c.ts.hour, c.ts.minute) != (0, 0):
        r.reject("misaligned_timestamp", ts=c.ts.isoformat())
    if c.timeframe == "W1" and c.ts.weekday() != 0:
        r.reject("misaligned_timestamp", ts=c.ts.isoformat(), note="weekly bars must start Monday 00:00 UTC")
    if c.bid_close is not None and c.ask_close is not None and c.ask_close < c.bid_close:
        r.reject("crossed_spread")
    return r


def validate_quote(q: Quote, now: datetime, max_age: timedelta | None = timedelta(seconds=90)) -> Report:
    """max_age=None skips the age check: used at ingest, because staleness depends on *when* the data is
    read, so it is evaluated by readers (snapshot builder), not stored as a property of the record."""
    r = Report()
    inst = instruments.get(q.instrument)
    if q.ts > now + FUTURE_SKEW:
        r.reject("future_timestamp")
    if q.bid <= 0 or q.ask <= 0:
        r.reject("non_positive_price")
    if q.ask < q.bid:
        r.reject("crossed_spread", bid=str(q.bid), ask=str(q.ask))
    age = now - q.ts
    if max_age is not None and age > max_age:
        if is_open(inst.asset_class, now):
            r.reject("stale", age_seconds=int(age.total_seconds()))
        else:
            r.warn("market_closed", age_seconds=int(age.total_seconds()))
    return r


def validate_news(n: NewsRecord, now: datetime) -> Report:
    r = Report()
    if not n.url.startswith(("https://", "http://")):
        r.reject("invalid_source_url")
    if not n.title:
        r.reject("missing_title")
    if n.published_at > now + FUTURE_SKEW:
        r.reject("future_timestamp", published_at=n.published_at.isoformat())
    if now - n.published_at > timedelta(days=7):
        r.warn("old_article", published_at=n.published_at.isoformat())
    return r


# ---------- series ----------


def validate_series(candles: list[Candle], now: datetime) -> Report:
    """Checks a (single instrument, single timeframe) series for duplicates, ordering, gaps, spikes."""
    r = Report()
    if not candles:
        r.reject("empty_series")
        return r
    keys = {(c.instrument, c.timeframe) for c in candles}
    if len(keys) > 1:
        r.reject("mixed_series", series=sorted(map(list, keys)))
        return r
    inst = instruments.get(candles[0].instrument)
    tf_name = candles[0].timeframe
    tf = duration(tf_name)
    seen: set[datetime] = set()
    dups = [c.ts.isoformat() for c in candles if c.ts in seen or seen.add(c.ts)]
    if dups:
        r.reject("duplicate_timestamps", timestamps=dups[:10], count=len(dups))
    ordered = sorted(candles, key=lambda c: c.ts)
    if [c.ts for c in candles] != [c.ts for c in ordered]:
        r.warn("unordered")
    for c in ordered:
        rep = validate_candle(c, now)
        for issue in rep.issues:
            (r.reject if issue["severity"] == "error" else r.warn)(issue["code"], ts=c.ts.isoformat())

    # Gaps: bars missing while the market was open (D1/W1 skip: provider aligns sessions differently).
    if tf < timedelta(days=1):
        unexpected = 0
        examples = []
        for a, b in itertools.pairwise(ordered):
            t = a.ts + tf
            while t < b.ts:
                if bar_overlaps_open(inst.asset_class, t, tf):
                    unexpected += 1
                    if len(examples) < 5:
                        examples.append(t.isoformat())
                t += tf
        # OANDA omits bars with zero ticks, so a few missing bars are normal in quiet periods.
        if unexpected:
            r.warn("missing_bars", count=unexpected, examples=examples)

    # Spikes: single-bar range far above recent typical range (flag, never auto-delete).
    ranges = [c.high - c.low for c in ordered]
    if len(ranges) >= 30:
        typical = sorted(ranges)[len(ranges) // 2]
        if typical > 0:
            for c, rg in zip(ordered, ranges, strict=True):
                if rg > typical * 15:
                    r.warn("suspicious_spike", ts=c.ts.isoformat(), range=str(rg), median_range=str(typical))
    return r


def freshness(candles: list[Candle], now: datetime) -> dict:
    """Is the newest bar as recent as it should be? Accounts for market closures."""
    if not candles:
        return {"status": "missing", "latest": None}
    inst = instruments.get(candles[0].instrument)
    tf = duration(candles[0].timeframe)
    latest = max(c.ts for c in candles)
    # The newest bar (possibly incomplete) should have started within 2 bar-lengths (min 10 minutes).
    allowed = max(tf * 2, timedelta(minutes=10))
    age = now - latest
    if age <= allowed:
        status = "fresh"
    elif not is_open(inst.asset_class, now) or not bar_overlaps_open(
        inst.asset_class, now - allowed, allowed
    ):
        status = "market_closed"
    else:
        status = "stale"
    return {"status": status, "latest": latest.isoformat(), "age_seconds": int(age.total_seconds())}


def compare_providers(a: list[Candle], b: list[Candle], tolerance_pct: Decimal = Decimal("0.15")) -> Report:
    """Flags closes that differ between two providers by more than tolerance (percent)."""
    r = Report()
    bmap = {c.ts: c for c in b}
    for ca in a:
        cb = bmap.get(ca.ts)
        if cb is None:
            continue
        diff = abs(ca.close - cb.close) / ca.close * 100
        if diff > tolerance_pct:
            r.warn(
                "provider_discrepancy",
                ts=ca.ts.isoformat(),
                providers=[ca.provider, cb.provider],
                closes=[str(ca.close), str(cb.close)],
                diff_pct=f"{diff:.4f}",
            )
    return r
