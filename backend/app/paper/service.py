"""The paper account, driven by stored data only: approved decisions in, simulated orders and positions out.

`tick()` is idempotent and safe to run every minute:
1. every approved decision not yet acted on becomes an order (or a rejected order, with the reason);
2. pending orders fill at the first price observed after they were sent (see engine.py), or expire;
3. open positions are walked through the bars that have arrived since, and closed at stop, target or time.

Decisions that were not approved (NO TRADE, NEUTRAL / WAIT, vetoed) are recommendations only and create
no order. There is no broker code path: nothing here can send an order anywhere.
"""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.data import instruments, queries
from app.models import (
    CandleRow,
    ConsensusReportRow,
    PaperAccountRow,
    PaperOrderRow,
    PaperPositionRow,
    QuoteRow,
    SystemEvent,
)
from app.paper import engine
from app.predictions import horizons

ACCOUNT = "default"
D = Decimal


def _contract(symbol: str) -> instruments.Contract:
    c = instruments.get(symbol).contract
    if c is None:
        raise ValueError(f"{symbol} has no paper-trading contract")
    return c


def costs(symbol: str = "XAUUSD") -> engine.Costs:
    """Gold's costs are the dashboard-editable PAPER_* settings; other markets use their contract's fixed
    assumptions (stated on the Paper page)."""
    s = get_settings()
    if symbol != "XAUUSD":
        k = _contract(symbol)
        return engine.Costs(
            spread=k.spread,
            slippage=k.slippage,
            commission_per_oz=0.0,
            swap_long_per_oz=k.swap_long,
            swap_short_per_oz=k.swap_short,
            latency_seconds=s.paper_latency_seconds,
            tp_trade_through=k.tp_trade_through,
        )
    return engine.Costs(
        spread=s.paper_spread_usd,
        slippage=s.paper_slippage_usd,
        commission_per_oz=s.paper_commission_per_oz,
        swap_long_per_oz=s.paper_swap_long_per_oz,
        swap_short_per_oz=s.paper_swap_short_per_oz,
        latency_seconds=s.paper_latency_seconds,
        tp_trade_through=s.paper_tp_trade_through_usd,
    )


def _min_qty(symbol: str) -> float:
    return get_settings().paper_min_qty_oz if symbol == "XAUUSD" else _contract(symbol).min_qty


def _fx(symbol: str, price: float) -> float:
    return instruments.usd_per_quote(symbol, price)


def _fmt(symbol: str, x: float | None) -> str:
    return instruments.fmt_price(symbol, x)


def assumptions(symbol: str = "XAUUSD") -> dict:
    s = get_settings()
    if symbol != "XAUUSD":
        k = _contract(symbol)
        inst = instruments.get(symbol)
        return {
            "instrument": symbol,
            "unit": k.unit,
            "price_currency": "USDT" if inst.asset_class == "crypto" else inst.quote,
            "spread": k.spread,
            "slippage": k.slippage,
            "tp_trade_through": k.tp_trade_through,
            "commission_per_unit": 0.0,
            "swap_long_per_unit_night": k.swap_long,
            "swap_short_per_unit_night": k.swap_short,
            "rollover": "17:00 New York, Wednesday counts 3" if k.rollover == "ny" else "00:00 UTC daily",
            "qty_step": k.qty_step,
            "min_qty": k.min_qty,
            "latency_seconds": s.paper_latency_seconds,
            "order_ttl_minutes": s.paper_order_ttl_minutes,
            "signal_max_age_minutes": s.paper_signal_max_age_minutes,
            "max_hold": "the decision's horizon (4 h, 1 day, 3 days or 1 week)",
            "max_hold_hours": s.paper_max_hold_hours,
            "max_leverage": s.paper_max_leverage,
            "risk_per_trade_pct": s.risk_per_trade_pct,
            "min_rr": s.risk_min_rr,
            "partial_fills": "not modelled (all-or-nothing orders)",
            "note": "fixed assumptions for this market; real costs differ by broker",
        }
    return {
        "spread_usd": s.paper_spread_usd,
        "slippage_usd": s.paper_slippage_usd,
        "commission_per_oz": s.paper_commission_per_oz,
        "swap_long_per_oz_night": s.paper_swap_long_per_oz,
        "swap_short_per_oz_night": s.paper_swap_short_per_oz,
        "latency_seconds": s.paper_latency_seconds,
        "tp_trade_through_usd": s.paper_tp_trade_through_usd,
        "order_ttl_minutes": s.paper_order_ttl_minutes,
        "signal_max_age_minutes": s.paper_signal_max_age_minutes,
        "max_hold": "the decision's horizon (4 h, 1 day, 3 days or 1 week)",
        "max_hold_hours": s.paper_max_hold_hours,
        "max_leverage": s.paper_max_leverage,
        "risk_per_trade_pct": s.risk_per_trade_pct,
        "min_rr": s.risk_min_rr,
        "partial_fills": "not modelled (all-or-nothing orders)",
    }


def account(db: Session) -> PaperAccountRow:
    a = db.scalars(select(PaperAccountRow).where(PaperAccountRow.name == ACCOUNT)).first()
    if a is None:
        a = PaperAccountRow(
            name=ACCOUNT,
            starting_balance=D(str(get_settings().paper_starting_balance)),
            assumptions=assumptions(),
        )
        db.add(a)
        db.commit()
    return a


def _f(x) -> float | None:
    return None if x is None else float(x)


def _d(x: float | None) -> Decimal | None:
    return None if x is None else D(str(round(x, 4)))


# ---------- prices ----------


def observations(db: Session, symbol: str, since: datetime) -> list[engine.Obs]:
    """Quotes, and the opens of complete M5 bars, from `since` on."""
    out = []
    provider = queries.primary_provider(symbol)
    for q in db.scalars(
        select(QuoteRow)
        .where(
            QuoteRow.instrument == symbol,
            QuoteRow.provider == provider,
            QuoteRow.ts >= since,
            QuoteRow.validation_status != "rejected",
        )
        .order_by(QuoteRow.ts)
        .limit(5000)
    ).all():
        mid = float((q.bid + q.ask) / 2)
        real = q.quote_type != "last" and q.ask > q.bid
        out.append(
            engine.Obs(q.ts, mid, float(q.bid) if real else None, float(q.ask) if real else None, "quote")
        )
    for b in bars(db, symbol, since, provider):
        out.append(engine.Obs(b.ts, b.open, source="bar_open"))
    return out


def bars(db: Session, symbol: str, since: datetime, provider: str | None = None) -> list[engine.Bar]:
    """Complete M5 bars from `since` on (M15 if no M5 is stored for the period)."""
    provider = provider or queries.primary_provider(symbol)
    for tf in ("M5", "M15"):
        rows = db.scalars(
            select(CandleRow)
            .where(
                CandleRow.instrument == symbol,
                CandleRow.timeframe == tf,
                CandleRow.provider == provider,
                CandleRow.ts >= since,
                CandleRow.complete.is_(True),
                CandleRow.validation_status != "rejected",
            )
            .order_by(CandleRow.ts)
            .limit(20000)
        ).all()
        if rows:
            return [
                engine.Bar(r.ts, float(r.open), float(r.high), float(r.low), float(r.close)) for r in rows
            ]
    return []


def last_obs(db: Session, symbol: str) -> engine.Obs | None:
    """The most recent price: the latest quote or the latest bar close, whichever is newer."""
    q = db.scalars(
        select(QuoteRow)
        .where(
            QuoteRow.instrument == symbol,
            QuoteRow.provider == queries.primary_provider(symbol),
            QuoteRow.validation_status != "rejected",
        )
        .order_by(QuoteRow.ts.desc())
        .limit(1)
    ).first()
    b = db.scalars(
        select(CandleRow)
        .where(
            CandleRow.instrument == symbol,
            CandleRow.timeframe == "M5",
            CandleRow.provider == queries.primary_provider(symbol),
            CandleRow.validation_status != "rejected",
        )
        .order_by(CandleRow.ts.desc())
        .limit(1)
    ).first()
    cands = []
    if q is not None:
        real = q.quote_type != "last" and q.ask > q.bid
        cands.append(
            engine.Obs(
                q.ts,
                float((q.bid + q.ask) / 2),
                float(q.bid) if real else None,
                float(q.ask) if real else None,
                "quote",
            )
        )
    if b is not None:
        cands.append(engine.Obs(b.ts + timedelta(minutes=5), float(b.close), source="bar_close"))
    return max(cands, key=lambda o: o.ts) if cands else None


# ---------- the account ----------


def balance(db: Session, a: PaperAccountRow) -> float:
    closed = db.scalars(
        select(PaperPositionRow.net_pnl).where(
            PaperPositionRow.account_id == a.id, PaperPositionRow.status == "closed"
        )
    ).all()
    return float(a.starting_balance) + sum(float(x) for x in closed)


def _event(db: Session, kind: str, message: str, payload: dict, level: str = "info") -> None:
    db.add(SystemEvent(level=level, source="paper", event_type=kind, message=message, payload=payload))


def _open_position(db: Session, a: PaperAccountRow, symbol: str) -> PaperPositionRow | None:
    return db.scalars(
        select(PaperPositionRow).where(
            PaperPositionRow.account_id == a.id,
            PaperPositionRow.instrument == symbol,
            PaperPositionRow.status == "open",
        )
    ).first()


def _reject(order: PaperOrderRow, reason: str, status: str = "rejected") -> None:
    order.status, order.reason = status, reason


def _new_orders(db: Session, a: PaperAccountRow, symbol: str, now: datetime) -> list[str]:
    s = get_settings()
    done = select(PaperOrderRow.consensus_id).where(PaperOrderRow.consensus_id.is_not(None))
    fresh = db.scalars(
        select(ConsensusReportRow)
        .where(
            ConsensusReportRow.instrument == symbol,
            ConsensusReportRow.approved.is_(True),
            ConsensusReportRow.created_at >= a.created_at,
            ConsensusReportRow.id.not_in(done),
        )
        .order_by(ConsensusReportRow.created_at)
    ).all()
    log = []
    for c in fresh:
        plan = c.trade_plan or {}
        side = "buy" if plan.get("side") == "long" else "sell"
        o = PaperOrderRow(
            account_id=a.id,
            consensus_id=c.id,
            instrument=symbol,
            purpose="open",
            side=side,
            status="pending",
            requested_at=now,
            plan=plan | {"decision": c.decision},
        )
        db.add(o)
        age = (now - c.created_at).total_seconds() / 60
        pos = _open_position(db, a, symbol)
        if age > s.paper_signal_max_age_minutes:
            _reject(
                o,
                f"the decision was {age:.0f} min old when seen (limit {s.paper_signal_max_age_minutes} min)",
            )
        elif pos is not None and (pos.side == "long") == (side == "buy"):
            _reject(o, f"a {pos.side} position is already open")
        elif pos is not None:
            pending_close = db.scalars(
                select(PaperOrderRow).where(
                    PaperOrderRow.position_id == pos.id,
                    PaperOrderRow.purpose == "close",
                    PaperOrderRow.status == "pending",
                )
            ).first()
            if pending_close is None:
                db.add(
                    PaperOrderRow(
                        account_id=a.id,
                        position_id=pos.id,
                        instrument=symbol,
                        purpose="close",
                        side="sell" if pos.side == "long" else "buy",
                        status="pending",
                        requested_at=now,
                        qty=pos.qty,
                        reason="opposite decision",
                        plan={"decision": c.decision},
                    )
                )
        db.flush()
        log.append(f"{c.decision}: order {o.status}{' (' + o.reason + ')' if o.reason else ''}")
        if o.status == "rejected":
            _event(
                db,
                "paper.rejected",
                f"Paper order for {c.decision} not placed: {o.reason}",
                {"order_id": str(o.id), "consensus_id": str(c.id)},
                "warning",
            )
    return log


def _close(
    db: Session, pos: PaperPositionRow, ts, price: float, mid: float, reason: str, c: engine.Costs
) -> None:
    sym = pos.instrument
    nights = engine.rollovers(pos.opened_at, ts, _contract(sym).rollover)
    p = engine.pnl(
        pos.side,
        float(pos.qty),
        float(pos.entry_price),
        price,
        float(pos.entry_mid),
        mid,
        nights,
        c,
        _fx(sym, price),
    )
    pos.status, pos.closed_at, pos.exit_price, pos.exit_mid, pos.exit_reason = (
        "closed",
        ts,
        _d(price),
        _d(mid),
        reason,
    )
    pos.gross_pnl, pos.execution_cost = _d(p["gross_pnl"]), _d(p["execution_cost"])
    pos.commission, pos.swap, pos.net_pnl = _d(p["commission"]), _d(p["swap"]), _d(p["net_pnl"])
    pos.r_multiple = round(p["net_pnl"] / float(pos.risk_usd), 2) if float(pos.risk_usd) else None
    r = "" if pos.r_multiple is None else f" ({pos.r_multiple:+.2f} R)"
    _event(
        db,
        "paper.exit",
        f"Paper {sym} {pos.side} closed ({reason}) at {_fmt(sym, price)}: net {p['net_pnl']:+.2f} USD{r}",
        {"position_id": str(pos.id), **p, "nights": nights},
    )


def hold_hours(plan: dict | None) -> float:
    """A position is held for the decision's horizon (the time the judgement was made for); without one, for
    PAPER_MAX_HOLD_HOURS."""
    h = horizons.normalize((plan or {}).get("horizon"))
    return float(horizons.HOURS[h]) if h else get_settings().paper_max_hold_hours


def _fill_orders(db: Session, a: PaperAccountRow, symbol: str, now: datetime, c: engine.Costs) -> list[str]:
    s = get_settings()
    pending = db.scalars(
        select(PaperOrderRow).where(
            PaperOrderRow.account_id == a.id,
            PaperOrderRow.instrument == symbol,
            PaperOrderRow.status == "pending",
        )
    ).all()
    if not pending:
        return []
    obs = observations(db, symbol, min(o.requested_at for o in pending))
    log = []
    # Closes first, so a reversal's entry can follow the close on the same price.
    for o in sorted(pending, key=lambda o: (o.purpose != "close", o.requested_at)):
        ob = engine.first_obs_after(obs, o.requested_at, c)
        expired = now - o.requested_at > timedelta(minutes=s.paper_order_ttl_minutes)
        if o.purpose == "close":
            pos = db.get(PaperPositionRow, o.position_id)
            if pos is None or pos.status != "open":
                _reject(o, "the position was already closed", "cancelled")
                continue
            if ob is None:
                continue  # a close never expires: it waits for the next price
            f = engine.market_fill(o.side, ob, c)
            o.status, o.filled_at, o.fill_price, o.fill_mid = "filled", f.ts, _d(f.price), _d(f.mid)
            o.spread_cost, o.slippage, o.price_source = _d(f.spread_cost), _d(f.slippage), f.source
            _close(db, pos, f.ts, f.price, f.mid, "opposite_signal", c)
            log.append(f"closed {pos.side} on the opposite decision at {_fmt(symbol, f.price)}")
            continue

        if ob is None or _open_position(db, a, symbol) is not None:
            if expired:
                why = (
                    "the previous position was still open"
                    if ob is not None
                    else f"no price observed within {s.paper_order_ttl_minutes} min (market closed or data delayed)"
                )
                _reject(o, why, "cancelled")
                _event(
                    db, "paper.rejected", f"Paper order cancelled: {why}", {"order_id": str(o.id)}, "warning"
                )
            continue
        f = engine.market_fill(o.side, ob, c)
        stop, target = float(o.plan["stop"]), _f(o.plan.get("target"))
        long_ = o.side == "buy"
        k = _contract(symbol)
        op = engine.open_check(
            long_,
            f,
            stop,
            target,
            s.risk_min_rr,
            balance(db, a),
            s.risk_per_trade_pct,
            s.paper_max_leverage,
            _min_qty(symbol),
            c,
            k.qty_step,
            _fx(symbol, f.price),
            k.unit,
            instruments.get(symbol).price_decimals,
        )
        qty, rr, why, note = op.qty, op.rr, op.why, op.note
        if why:
            _reject(o, why)
            _event(db, "paper.rejected", f"Paper order rejected: {why}", {"order_id": str(o.id)}, "warning")
            log.append(f"rejected: {why}")
            continue
        o.status, o.filled_at, o.fill_price, o.fill_mid, o.qty = (
            "filled",
            f.ts,
            _d(f.price),
            _d(f.mid),
            _d(qty),
        )
        o.spread_cost, o.slippage, o.price_source = _d(f.spread_cost), _d(f.slippage), f.source
        if note:
            o.reason = note
        risk_usd = op.risk_usd
        pos = PaperPositionRow(
            account_id=a.id,
            entry_order_id=o.id,
            consensus_id=o.consensus_id,
            instrument=symbol,
            side="long" if long_ else "short",
            qty=_d(qty),
            entry_price=_d(f.price),
            entry_mid=_d(f.mid),
            stop=_d(stop),
            target=_d(target),
            planned_rr=_f(o.plan.get("reward_risk")),
            rr_at_fill=round(rr, 2) if rr else None,
            risk_usd=_d(risk_usd),
            opened_at=f.ts,
            max_hold_until=f.ts + timedelta(hours=hold_hours(o.plan)),
            status="open",
            assumptions=assumptions(symbol),
        )
        db.add(pos)
        db.flush()
        _event(
            db,
            "paper.entry",
            f"Paper {symbol} {pos.side} {qty:g} {k.unit} opened at {_fmt(symbol, f.price)} "
            f"(stop {_fmt(symbol, stop)}, target {_fmt(symbol, target)})",
            {"position_id": str(pos.id), "order_id": str(o.id), "consensus_id": str(o.consensus_id)},
        )
        log.append(f"opened {pos.side} {qty:g} {k.unit} at {_fmt(symbol, f.price)}")
    return log


def _manage(db: Session, a: PaperAccountRow, symbol: str, c: engine.Costs) -> list[str]:
    log = []
    for pos in db.scalars(
        select(PaperPositionRow).where(
            PaperPositionRow.account_id == a.id,
            PaperPositionRow.instrument == symbol,
            PaperPositionRow.status == "open",
        )
    ).all():
        ex = engine.evaluate(
            pos.side,
            float(pos.stop),
            _f(pos.target),
            pos.opened_at,
            pos.max_hold_until,
            bars(db, symbol, pos.opened_at),
            c,
        )
        if ex:
            _close(db, pos, ex.ts, ex.price, ex.mid, ex.reason, c)
            log.append(f"closed {pos.side} ({ex.reason}) at {_fmt(symbol, ex.price)}")
    return log


def tick(db: Session, symbol: str = "XAUUSD", now: datetime | None = None) -> dict:
    s = get_settings()
    if not s.paper_trading_enabled:
        return {"status": "disabled"}
    now = now or datetime.now(UTC)
    a = account(db)
    c = costs(symbol)
    log = _new_orders(db, a, symbol, now)
    log += _fill_orders(db, a, symbol, now, c)
    log += _manage(db, a, symbol, c)
    db.commit()
    return {"status": "ok", "account_id": str(a.id), "actions": log}


# ---------- views ----------


def serialize_position(
    p: PaperPositionRow, o: engine.Obs | None = None, c: engine.Costs | None = None
) -> dict:
    out = {
        "id": str(p.id),
        "consensus_id": str(p.consensus_id) if p.consensus_id else None,
        "instrument": p.instrument,
        "side": p.side,
        "qty": float(p.qty),
        "unit": _contract(p.instrument).unit,
        "entry_price": float(p.entry_price),
        "entry_mid": float(p.entry_mid),
        "stop": float(p.stop),
        "target": _f(p.target),
        "planned_rr": p.planned_rr,
        "rr_at_fill": p.rr_at_fill,
        "risk_usd": float(p.risk_usd),
        "opened_at": p.opened_at.isoformat(),
        "max_hold_until": p.max_hold_until.isoformat(),
        "status": p.status,
        "closed_at": p.closed_at.isoformat() if p.closed_at else None,
        "exit_price": _f(p.exit_price),
        "exit_reason": p.exit_reason,
        "gross_pnl": _f(p.gross_pnl),
        "execution_cost": _f(p.execution_cost),
        "commission": _f(p.commission),
        "swap": _f(p.swap),
        "net_pnl": _f(p.net_pnl),
        "r_multiple": p.r_multiple,
    }
    if p.status == "open" and o is not None and c is not None:
        nights = engine.rollovers(p.opened_at, o.ts, _contract(p.instrument).rollover)
        out["floating_pnl"] = engine.floating(
            p.side, float(p.qty), float(p.entry_price), o, nights, c, _fx(p.instrument, o.mid)
        )
        out["mark"] = {"price": o.mid, "at": o.ts.isoformat(), "source": o.source}
    return out


def serialize_order(o: PaperOrderRow) -> dict:
    return {
        "id": str(o.id),
        "instrument": o.instrument,
        "consensus_id": str(o.consensus_id) if o.consensus_id else None,
        "position_id": str(o.position_id) if o.position_id else None,
        "purpose": o.purpose,
        "side": o.side,
        "status": o.status,
        "reason": o.reason,
        "requested_at": o.requested_at.isoformat(),
        "decision": (o.plan or {}).get("decision"),
        "plan": o.plan,
        "qty": _f(o.qty),
        "filled_at": o.filled_at.isoformat() if o.filled_at else None,
        "fill_price": _f(o.fill_price),
        "fill_mid": _f(o.fill_mid),
        "spread_cost": _f(o.spread_cost),
        "slippage": _f(o.slippage),
        "price_source": o.price_source,
    }


def view(db: Session, symbol: str = "XAUUSD") -> dict:
    a = account(db)
    c = costs(symbol)
    o = last_obs(db, symbol)
    bal = balance(db, a)
    pos = _open_position(db, a, symbol)
    open_view = serialize_position(pos, o, c) if pos else None
    # One account is shared by every market: equity counts the floating P&L of all open positions.
    floating_pnl = (open_view or {}).get("floating_pnl", 0.0) or 0.0
    others = []
    for p in db.scalars(
        select(PaperPositionRow).where(
            PaperPositionRow.account_id == a.id,
            PaperPositionRow.status == "open",
            PaperPositionRow.instrument != symbol,
        )
    ).all():
        v = serialize_position(p, last_obs(db, p.instrument), costs(p.instrument))
        floating_pnl += v.get("floating_pnl", 0.0) or 0.0
        others.append(v)
    floating_pnl = round(floating_pnl, 2)
    return {
        "account": {
            "id": str(a.id),
            "created_at": a.created_at.isoformat(),
            "currency": a.currency,
            "starting_balance": float(a.starting_balance),
            "balance": round(bal, 2),
            "floating_pnl": floating_pnl,
            "equity": round(bal + floating_pnl, 2),
            "return_pct": round((bal + floating_pnl) / float(a.starting_balance) * 100 - 100, 2),
        },
        "enabled": get_settings().paper_trading_enabled,
        "instrument": symbol,
        "unit": _contract(symbol).unit,
        "price_decimals": instruments.get(symbol).price_decimals,
        "open_position": open_view,
        "other_open_positions": others,
        "pending_orders": [
            serialize_order(x)
            for x in db.scalars(
                select(PaperOrderRow).where(
                    PaperOrderRow.account_id == a.id,
                    PaperOrderRow.status == "pending",
                    PaperOrderRow.instrument == symbol,
                )
            ).all()
        ],
        "mark": {"price": o.mid, "at": o.ts.isoformat(), "source": o.source} if o else None,
        "assumptions": assumptions(symbol),
        "account_assumptions": a.assumptions,
    }


def positions(db: Session, status: str | None = None, limit: int = 100) -> list[dict]:
    a = account(db)
    q = select(PaperPositionRow).where(PaperPositionRow.account_id == a.id)
    if status:
        q = q.where(PaperPositionRow.status == status)
    rows = db.scalars(q.order_by(PaperPositionRow.opened_at.desc()).limit(limit)).all()
    return [serialize_position(p) for p in rows]


def orders(db: Session, limit: int = 100) -> list[dict]:
    a = account(db)
    rows = db.scalars(
        select(PaperOrderRow)
        .where(PaperOrderRow.account_id == a.id)
        .order_by(PaperOrderRow.requested_at.desc(), PaperOrderRow.created_at.desc())
        .limit(limit)
    ).all()
    return [serialize_order(o) for o in rows]


def performance(db: Session) -> dict:
    from app.paper import metrics

    a = account(db)
    closed = [
        serialize_position(p)
        for p in db.scalars(
            select(PaperPositionRow).where(
                PaperPositionRow.account_id == a.id, PaperPositionRow.status == "closed"
            )
        ).all()
    ]
    curve = metrics.equity_curve(float(a.starting_balance), a.created_at.isoformat(), closed)
    n_dec = db.scalar(
        select(ConsensusReportRow.id).where(ConsensusReportRow.created_at >= a.created_at).limit(1)
    )
    return {
        "summary": metrics.summary(closed),
        "equity_curve": curve,
        "drawdown": metrics.drawdown(curve),
        "since": a.created_at.isoformat(),
        "has_decisions": n_dec is not None,
    }


def get_position(db: Session, pid: str) -> PaperPositionRow | None:
    try:
        return db.get(PaperPositionRow, uuid.UUID(pid))
    except ValueError:
        return None
