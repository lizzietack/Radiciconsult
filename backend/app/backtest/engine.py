"""Rules backtest: replays stored XAUUSD history through the live risk rules and the paper simulator (pure).

What it tests, and what it does not:

* The **direction** comes from a simple, published rule (see SIGNALS), never from the AI analysts or Claude.
  Those cannot be replayed honestly on past dates: a model asked about a past date may already know what
  happened next, and re-running them costs model calls. The result measures the risk rules and the
  execution model, with a mechanical signal in place of the team.
* **No look-ahead.** A decision is made at the close of each H4 bar and sees only bars that had closed by
  then. It fills at the open of the first H1 bar starting at or after that moment (the first price after
  the decision) and exits are walked on later H1 bars.
* The **same code as live** sizes and checks every trade: `risk_legs` (stop and target), the consensus risk
  review (`decision._review`: minimum reward:risk, event blackout, extreme volatility), and the paper
  engine (`open_check`, `market_fill`, `evaluate`, `rollovers`, `pnl`).
* **Differences from the live paper account**, all stated with the result: exits are walked on H1 bars
  (live uses M5), so a stop and target inside the same hour count as the stop; the order delay of a few
  seconds is below the resolution of hourly bars, so the entry is the next bar's open plus slippage; there
  is no Risk Officer rating and no data-quality gate (stored, validated bars only).
"""

from bisect import bisect_left
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta

from app.analysis import indicators as ind
from app.analysis.evidence import risk_legs
from app.consensus.decision import _plan, _review
from app.paper import engine as pe
from app.paper import metrics

WINDOW = 300  # H4 bars visible at each decision, as in the live evidence catalogue
H4 = timedelta(hours=4)

SIGNALS = {
    "h4_structure": "H4 market structure: long after a higher high and higher low, short after a lower high "
    "and lower low (the trend the Technical Analyst reports), otherwise no trade.",
    "ema_trend": "EMA trend: long when the H4 close is above EMA20 and EMA20 is above EMA50, short in the "
    "mirror case, otherwise no trade.",
}


def signal(name: str, window: list[ind.Bar]) -> str | None:
    """'long', 'short' or None, from closed H4 bars only."""
    if name == "h4_structure":
        t = ind.structure(window[-150:])["trend"]
        return "long" if t == "up" else "short" if t == "down" else None
    if name == "ema_trend":
        closes = [b.close for b in window]
        e20, e50 = ind.ema(closes, 20), ind.ema(closes, 50)
        if e20 is None or e50 is None:
            return None
        if closes[-1] > e20 > e50:
            return "long"
        if closes[-1] < e20 < e50:
            return "short"
        return None
    raise ValueError(f"unknown signal {name!r}")


@dataclass(frozen=True)
class Params:
    signal: str
    start: datetime
    end: datetime
    starting_balance: float
    risk_per_trade_pct: float
    stop_atr_multiple: float
    min_rr: float
    event_blackout_hours: float
    extreme_vol_percentile: float
    max_hold_hours: float
    max_leverage: float
    min_qty: float
    order_ttl_minutes: float
    costs: pe.Costs


@dataclass
class Result:
    trades: list[dict] = field(default_factory=list)
    counts: dict = field(default_factory=dict)
    vetoes: dict = field(default_factory=dict)
    rejections: dict = field(default_factory=dict)
    open_at_end: dict | None = None


def _bump(d: dict, k: str) -> None:
    d[k] = d.get(k, 0) + 1


def _veto_kind(v: str) -> str:
    if "reward:risk" in v and "below" in v:
        return "reward:risk below the minimum"
    if "reward:risk cannot be measured" in v:
        return "no target level"
    if "high-impact event" in v:
        return "event blackout"
    if "volatility" in v:
        return "extreme volatility"
    return v


def _reject_kind(v: str) -> str:
    if "below the minimum" in v and "reward:risk" in v:
        return "reward:risk at the fill below the minimum"
    if "moved past" in v:
        return "price moved past the stop or target before the fill"
    if "position size" in v:
        return "position below the minimum size"
    if "no price" in v:
        return "no price within the order time limit"
    return v


def hours_to_next_event(events: list[datetime], t: datetime) -> float | None:
    """As the live catalogue: the first high-impact event no more than an hour in the past, within 7 days."""
    i = bisect_left(events, t - timedelta(hours=1))
    if i < len(events) and events[i] <= t + timedelta(days=7):
        return (events[i] - t).total_seconds() / 3600
    return None


class Sim:
    """One simulated paper account, fed approved decisions in time order. Mirrors the live account: one
    position at a time, a same-side decision is ignored while a position is open, an opposite one closes it
    at the next price and then opens the new one."""

    def __init__(self, h1: list[pe.Bar], p: Params, res: Result):
        self.h1, self.h1_ts, self.p, self.res = h1, [b.ts for b in h1], p, res
        self.c0 = replace(p.costs, latency_seconds=0)  # seconds are below hourly resolution (see docstring)
        self.balance = p.starting_balance
        self.pos: dict | None = None

    def _bars(self, a: datetime, b: datetime) -> list[pe.Bar]:
        return self.h1[bisect_left(self.h1_ts, a) : bisect_left(self.h1_ts, b)]

    def first_obs(self, t: datetime) -> pe.Obs | None:
        i = bisect_left(self.h1_ts, t)
        return pe.Obs(self.h1[i].ts, self.h1[i].open, source="H1 open") if i < len(self.h1) else None

    def _close(self, ts, price, mid, reason) -> None:
        pos, p = self.pos, self.p
        nights = pe.rollovers(pos["opened_at"], ts)
        r = pe.pnl(pos["side"], pos["qty"], pos["entry_price"], price, pos["entry_mid"], mid, nights, p.costs)
        self.balance += r["net_pnl"]
        pos |= r | {
            "closed_at": ts,
            "exit_price": round(price, 2),
            "exit_mid": round(mid, 2),
            "exit_reason": reason,
            "nights": nights,
            "r_multiple": round(r["net_pnl"] / pos["risk_usd"], 2) if pos["risk_usd"] else None,
            "balance_after": round(self.balance, 2),
        }
        self.res.trades.append(pos)
        self.pos = None

    def advance(self, until: datetime) -> None:
        """Apply any stop, target or time exit that happened before `until`."""
        pos = self.pos
        if pos is None:
            return
        ex = pe.evaluate(
            pos["side"],
            pos["stop"],
            pos["target"],
            pos["opened_at"],
            pos["max_hold_until"],
            self._bars(pos["opened_at"], until),
            self.p.costs,
        )
        if ex:
            self._close(ex.ts, ex.price, ex.mid, ex.reason)

    def decide(self, t: datetime, side: str, plan: dict, hold_hours: float, extra: dict | None = None) -> str:
        """An approved decision at t. Returns what happened: opened | same_side_open | rejected | no_data."""
        p, res = self.p, self.res
        self.advance(t)
        if self.pos is not None and self.pos["side"] == side:
            return "same_side_open"
        ob = self.first_obs(t)
        if ob is None:
            return "no_data"
        if ob.ts - t > timedelta(minutes=p.order_ttl_minutes):
            _bump(res.rejections, _reject_kind("no price"))
            return "rejected"
        if self.pos is not None:  # an approved opposite decision closes the position first, as live
            f = pe.market_fill("sell" if self.pos["side"] == "long" else "buy", ob, self.c0)
            self._close(f.ts, f.price, f.mid, "opposite_signal")
        f = pe.market_fill("buy" if side == "long" else "sell", ob, self.c0)
        op = pe.open_check(
            side == "long",
            f,
            plan["stop"],
            plan["target"],
            p.min_rr,
            self.balance,
            p.risk_per_trade_pct,
            p.max_leverage,
            p.min_qty,
            p.costs,
        )
        if op.why:
            _bump(res.rejections, _reject_kind(op.why))
            return "rejected"
        rr = plan.get("reward_risk")
        self.pos = (extra or {}) | {
            "side": side,
            "decided_at": t,
            "opened_at": f.ts,
            "qty": op.qty,
            "entry_price": round(f.price, 2),
            "entry_mid": round(f.mid, 2),
            "stop": plan["stop"],
            "target": plan["target"],
            "planned_rr": round(rr, 2) if rr else None,
            "rr_at_fill": round(op.rr, 2) if op.rr else None,
            "risk_usd": round(op.risk_usd, 2),
            "max_hold_until": f.ts + timedelta(hours=hold_hours),
        }
        return "opened"

    def finish(self) -> None:
        self.advance(
            self.p.end + timedelta(days=30)
        )  # later bars still close a position opened in the period
        if self.pos is not None:
            self.res.open_at_end = self.pos


def run(
    h4: list[ind.Bar], h4_ts: list[datetime], h1: list[pe.Bar], events: list[datetime], p: Params
) -> Result:
    """h4/h4_ts: complete H4 bars oldest first (ts = bar open). h1: complete H1 bars oldest first.
    events: sorted high-impact event times."""
    res = Result()
    sim = Sim(h1, p, res)
    dcfg = {
        "min_rr": p.min_rr,
        "event_blackout_hours": p.event_blackout_hours,
        "extreme_vol_percentile": p.extreme_vol_percentile,
        "risk_officer_can_veto": False,
    }
    first = max(WINDOW - 1, bisect_left(h4_ts, p.start - H4))
    for i in range(first, len(h4)):
        t = h4_ts[i] + H4  # the bar's close: the decision moment
        if t < p.start:
            continue
        if t > p.end:
            break
        window = h4[i - WINDOW + 1 : i + 1]
        price = window[-1].close
        a = ind.atr(window)
        if a is None:
            _bump(res.counts, "not enough history")
            continue
        _bump(res.counts, "decisions")
        side = signal(p.signal, window)
        if side is None:
            _bump(res.counts, "no signal")
            continue
        _bump(res.counts, f"{side} signals")
        lv = ind.levels(window[-150:], price, tolerance=a * 0.5)
        risk = {
            "price": price,
            **risk_legs(price, a, lv, p.stop_atr_multiple),
            "hours_to_next_high_impact": hours_to_next_event(events, t),
            "atr_percentile_h4": ind.atr_percentile(window),
        }
        plan = _plan(side, risk, None)
        vetoes = _review(plan, side, risk, {}, dcfg)
        if vetoes:
            _bump(res.counts, "vetoed")
            for v in vetoes:
                _bump(res.vetoes, _veto_kind(v))
            continue
        _bump(res.counts, "approved")
        out = sim.decide(t, side, plan, p.max_hold_hours)
        if out == "no_data":
            break  # the stored H1 bars end here
        if out == "same_side_open":
            _bump(res.counts, "approved, same side already open")
    sim.finish()
    return res


def report(res: Result, p: Params, h1: list[pe.Bar]) -> dict:
    closed = [
        {**t, "closed_at": t["closed_at"].isoformat()}
        for t in sorted(res.trades, key=lambda t: t["closed_at"])
    ]
    curve = metrics.equity_curve(p.starting_balance, p.start.isoformat(), closed)
    inside = [b for b in h1 if p.start <= b.ts <= p.end]
    hold = None
    if len(inside) >= 2:
        a, b = inside[0].open, inside[-1].close
        hold = {"from": a, "to": b, "change_pct": round((b / a - 1) * 100, 2)}

    def ser(t: dict) -> dict:
        return {k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in t.items()}

    return {
        "summary": metrics.summary(closed) | {"final_balance": curve[-1]["equity"]},
        "return_pct": round((curve[-1]["equity"] / p.starting_balance - 1) * 100, 2),
        "equity_curve": curve,
        "drawdown": metrics.drawdown(curve),
        "counts": res.counts,
        "vetoes": res.vetoes,
        "rejections": res.rejections,
        "trades": [ser(t) for t in sorted(res.trades, key=lambda t: t["opened_at"])],
        "open_at_end": ser(res.open_at_end) if res.open_at_end else None,
        "buy_and_hold": hold,
    }
