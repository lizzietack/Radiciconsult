"""Paper-trading execution model (pure: no database, no clock).

Prices and costs are in the instrument's quote currency per unit (per troy ounce in USD for gold). Money
results (risk, P&L) are converted to USD with `usd_per_quote`: 1 for XXX/USD pairs, 1/price for USD/XXX.

Rules, chosen to be realistic and never flattering:

* **Entries never fill on a touch.** An order sent at time T fills at the first price observed at or after
  T + latency (a quote, or the open of a later bar), on the right side of the spread, plus slippage.
* **Bid and ask.** If a quote carries a real bid/ask it is used; otherwise (last-price data) the configured
  spread is split around the price. Longs buy at the ask and sell at the bid; shorts the reverse.
* **Stops are stop-market orders.** If a bar opens beyond the stop (a gap), the fill is that bar's open, not
  the stop. Otherwise the fill is the stop. Slippage is added either way.
* **Take-profits are limit orders that need trading through**, by `tp_trade_through` beyond the level. A bar
  that opens beyond the target fills at that (better) open.
* **Bars are only used from the fill onwards** (bars starting at or after the fill time), and only complete
  bars. When one bar reaches both the stop and the target, the stop is assumed (the worse outcome).
* **Partial fills:** not modelled. Paper sizes are a few ounces against a deep market; the order is all or
  nothing, which is stated on the page.
* **Financing:** each 17:00 New York rollover held costs swap per ounce; Wednesday counts three nights (the
  weekend), as for spot metals.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

NEW_YORK = ZoneInfo("America/New_York")


@dataclass(frozen=True)
class Costs:
    spread: float
    slippage: float
    commission_per_oz: float
    swap_long_per_oz: float
    swap_short_per_oz: float
    latency_seconds: float
    tp_trade_through: float


@dataclass(frozen=True)
class Bar:
    ts: datetime
    open: float
    high: float
    low: float
    close: float


@dataclass(frozen=True)
class Obs:
    """One price observation: a quote, or a bar's open at the bar's start."""

    ts: datetime
    mid: float
    bid: float | None = None  # real bid/ask, when the source has them
    ask: float | None = None
    source: str = "quote"


def bid_ask(o: Obs, c: Costs) -> tuple[float, float]:
    if o.bid is not None and o.ask is not None and o.ask >= o.bid:
        return o.bid, o.ask
    return o.mid - c.spread / 2, o.mid + c.spread / 2


@dataclass(frozen=True)
class Fill:
    ts: datetime
    price: float  # effective price paid or received, after spread and slippage
    mid: float
    spread_cost: float  # per oz: distance from mid to the side traded
    slippage: float  # per oz
    source: str


def first_obs_after(obs: list[Obs], t: datetime, c: Costs) -> Obs | None:
    """The first observation at or after t + latency (orders never fill on prices seen before they arrive)."""
    due = t + timedelta(seconds=c.latency_seconds)
    after = [o for o in obs if o.ts >= due]
    return min(after, key=lambda o: o.ts) if after else None


def market_fill(side: str, o: Obs, c: Costs) -> Fill:
    """side: 'buy' or 'sell'."""
    bid, ask = bid_ask(o, c)
    if side == "buy":
        return Fill(o.ts, ask + c.slippage, o.mid, ask - o.mid, c.slippage, o.source)
    return Fill(o.ts, bid - c.slippage, o.mid, o.mid - bid, c.slippage, o.source)


def size(
    equity: float,
    entry: float,
    stop: float,
    risk_pct: float,
    max_leverage: float,
    min_qty: float,
    c: Costs,
    qty_step: float = 0.01,
    usd_per_quote: float = 1.0,
    unit: str = "oz",
) -> tuple[float, str | None]:
    """Units to trade so that being stopped out (including the exit's half-spread and slippage) loses about
    risk_pct of equity (in USD); capped by leverage on the USD notional; rounded down to qty_step.
    Returns (qty, reason if zero)."""
    per_unit = (abs(entry - stop) + c.spread / 2 + c.slippage + 2 * c.commission_per_oz) * usd_per_quote
    if per_unit <= 0 or equity <= 0:
        return 0.0, "no risk distance or no equity"
    qty = equity * risk_pct / 100 / per_unit
    cap = equity * max_leverage / (entry * usd_per_quote)
    capped = qty > cap
    qty = round(int(min(qty, cap) / qty_step + 1e-9) * qty_step, 8)
    if qty < min_qty:
        return 0.0, f"position size {qty:g} {unit} is below the minimum {min_qty:g} {unit}"
    return qty, ("capped by the leverage limit" if capped else None)


@dataclass(frozen=True)
class Opening:
    qty: float
    rr: float | None  # reward:risk measured from the fill price
    risk_usd: float  # loss if stopped, including the exit's costs
    why: str | None  # reason the entry is refused, or None
    note: str | None  # e.g. capped by leverage


def open_check(
    long_: bool,
    f: Fill,
    stop: float,
    target: float | None,
    min_rr: float,
    equity: float,
    risk_pct: float,
    max_leverage: float,
    min_qty: float,
    c: Costs,
    qty_step: float = 0.01,
    usd_per_quote: float = 1.0,
    unit: str = "oz",
    nd: int = 2,
) -> Opening:
    """Checks made when an entry fills, before a position is opened: the stop and target must still be on
    the right side of the fill, reward:risk from the fill must still meet the minimum, and the size must be
    at least the minimum. Shared by the paper account and the backtest."""
    risk_px = (f.price - stop) if long_ else (stop - f.price)
    reward_px = None if target is None else ((target - f.price) if long_ else (f.price - target))
    why = None
    if risk_px <= 0:
        why = f"price moved past the stop ({stop:.{nd}f}) before the order could fill (fill {f.price:.{nd}f})"
    elif reward_px is not None and reward_px <= 0:
        why = f"price moved past the target ({target:.{nd}f}) before the order could fill (fill {f.price:.{nd}f})"
    rr = None if why or reward_px is None else reward_px / risk_px
    if why is None and rr is not None and rr < min_rr:
        why = f"reward:risk at the fill price is {rr:.2f}, below the minimum {min_rr}"
    qty, note = 0.0, None
    if why is None:
        qty, note = size(
            equity, f.price, stop, risk_pct, max_leverage, min_qty, c, qty_step, usd_per_quote, unit
        )
        if qty == 0:
            why = note
    risk_usd = qty * (max(risk_px, 0) + c.spread / 2 + c.slippage + 2 * c.commission_per_oz) * usd_per_quote
    return Opening(qty, rr, risk_usd, why, note)


@dataclass(frozen=True)
class Exit:
    ts: datetime
    price: float
    mid: float
    reason: str  # stop | gap_stop | target | gap_target | time
    spread_cost: float
    slippage: float


def evaluate(
    side: str,
    stop: float,
    target: float | None,
    opened: datetime,
    max_hold_until: datetime,
    bars: list[Bar],
    c: Costs,
) -> Exit | None:
    """Walk complete bars that start at or after the fill; return the first exit, or None while still open.
    side: 'long' or 'short'."""
    h = c.spread / 2
    for b in sorted(bars, key=lambda b: b.ts):
        if b.ts < opened:
            continue
        if side == "long":
            o, hi, lo = b.open - h, b.high - h, b.low - h  # the bid: what a long can sell at
            if b.ts >= max_hold_until:
                return Exit(b.ts, o - c.slippage, b.open, "time", h, c.slippage)
            if o <= stop:
                return Exit(b.ts, o - c.slippage, b.open, "gap_stop", h, c.slippage)
            if target is not None and o >= target:
                return Exit(b.ts, o, b.open, "gap_target", h, 0.0)
            if lo <= stop:  # checked before the target: both in one bar counts as the stop
                return Exit(b.ts, stop - c.slippage, stop + h, "stop", h, c.slippage)
            if target is not None and hi >= target + c.tp_trade_through:
                return Exit(b.ts, target, target + h, "target", h, 0.0)
        else:
            o, hi, lo = b.open + h, b.high + h, b.low + h  # the ask: what a short buys back at
            if b.ts >= max_hold_until:
                return Exit(b.ts, o + c.slippage, b.open, "time", h, c.slippage)
            if o >= stop:
                return Exit(b.ts, o + c.slippage, b.open, "gap_stop", h, c.slippage)
            if target is not None and o <= target:
                return Exit(b.ts, o, b.open, "gap_target", h, 0.0)
            if hi >= stop:
                return Exit(b.ts, stop + c.slippage, stop - h, "stop", h, c.slippage)
            if target is not None and lo <= target - c.tp_trade_through:
                return Exit(b.ts, target, target - h, "target", h, 0.0)
    return None


def rollovers(start: datetime, end: datetime, kind: str = "ny") -> int:
    """Nights of financing between start and end. kind "ny": each 17:00 New York passed on a weekday,
    Wednesday counting 3 (the weekend), as for spot FX and metals. kind "utc": each 00:00 UTC passed."""
    if kind == "utc":
        first = start.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
        return max(0, (end - first) // timedelta(days=1) + 1) if end >= first else 0
    nights = 0
    day = start.astimezone(NEW_YORK).date()
    last = end.astimezone(NEW_YORK).date()
    while day <= last:
        roll = datetime(day.year, day.month, day.day, 17, 0, tzinfo=NEW_YORK)
        if start < roll <= end and roll.weekday() < 5:
            nights += 3 if roll.weekday() == 2 else 1
        day += timedelta(days=1)
    return nights


def pnl(
    side: str,
    qty: float,
    entry: float,
    exit_: float,
    entry_mid: float,
    exit_mid: float,
    nights: int,
    c: Costs,
    usd_per_quote: float = 1.0,
) -> dict:
    """Net P&L in USD from effective prices, with the costs broken out. 'Gross' is mid-to-mid, before any
    cost. usd_per_quote converts the quote currency at the exit (1 for XXX/USD)."""
    sign = 1 if side == "long" else -1
    k = usd_per_quote
    gross = sign * (exit_mid - entry_mid) * qty * k
    after_spread_slip = sign * (exit_ - entry) * qty * k
    commission = 2 * c.commission_per_oz * qty * k
    swap = nights * qty * (c.swap_long_per_oz if side == "long" else c.swap_short_per_oz) * k
    return {
        "gross_pnl": round(gross, 2),
        "execution_cost": round(gross - after_spread_slip, 2),  # spread and slippage, both legs
        "commission": round(commission, 2),
        "swap": round(swap, 2),
        "net_pnl": round(after_spread_slip - commission - swap, 2),
    }


def floating(
    side: str, qty: float, entry: float, o: Obs, nights: int, c: Costs, usd_per_quote: float = 1.0
) -> float:
    """Unrealised P&L in USD if closed now at the current bid (long) or ask (short), less costs so far."""
    bid, ask = bid_ask(o, c)
    px = bid - c.slippage if side == "long" else ask + c.slippage
    sign = 1 if side == "long" else -1
    swap = nights * qty * (c.swap_long_per_oz if side == "long" else c.swap_short_per_oz)
    return round((sign * (px - entry) * qty - 2 * c.commission_per_oz * qty - swap) * usd_per_quote, 2)
