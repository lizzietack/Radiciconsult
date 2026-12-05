"""Backtests on stored data: validation, data loading, running and storing results.

Runs read only stored, validated candles, stored calendar events and stored decisions. Nothing calls a
model or a broker. Loading more history is a separate, explicit action (`load_history`).
"""

from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.analysis import indicators as ind
from app.backtest import engine, replay
from app.core import runtime
from app.core.config import get_settings
from app.data import queries
from app.models import AppSetting, BacktestRunRow, CandleRow, ConsensusReportRow, EconomicEventRow
from app.paper import engine as pe

SYMBOL = "XAUUSD"
HISTORY_BARS = 5000  # the most one Twelve Data or OANDA request returns
HISTORY_KEY = "backtest.history_loaded_at"
HISTORY_COOLDOWN = timedelta(hours=6)
STALE_AFTER = timedelta(minutes=20)

# Settings a rules backtest may change (all bounded as on the Settings page).
RULES_SETTINGS = (
    "risk_per_trade_pct",
    "risk_stop_atr_multiple",
    "risk_min_rr",
    "risk_event_blackout_hours",
    "paper_max_hold_hours",
)
REPLAY_SETTINGS = (*replay.CONFIG_KEYS, "risk_stop_atr_multiple")
COST_SETTINGS = (
    "paper_spread_usd",
    "paper_slippage_usd",
    "paper_commission_per_oz",
    "paper_swap_long_per_oz",
    "paper_swap_short_per_oz",
    "paper_tp_trade_through_usd",
    "paper_max_leverage",
    "paper_order_ttl_minutes",
)


class Busy(Exception):
    pass


# ---------- what is stored ----------


def _range(db: Session, tf: str) -> dict:
    n, first, last = db.execute(
        select(func.count(), func.min(CandleRow.ts), func.max(CandleRow.ts)).where(
            CandleRow.instrument == SYMBOL,
            CandleRow.timeframe == tf,
            CandleRow.provider == queries.primary_provider(),
            CandleRow.complete.is_(True),
            CandleRow.validation_status != "rejected",
        )
    ).one()
    return {
        "bars": n,
        "first": first.isoformat() if first else None,
        "last": last.isoformat() if last else None,
    }


def coverage(db: Session) -> dict:
    """The stored history a backtest can use, and the earliest start a rules backtest can have."""
    h1, h4 = _range(db, "H1"), _range(db, "H4")
    ev = db.execute(
        select(
            func.count(), func.min(EconomicEventRow.scheduled_at), func.max(EconomicEventRow.scheduled_at)
        ).where(EconomicEventRow.importance == "high")
    ).one()
    dec = db.execute(
        select(
            func.count(), func.min(ConsensusReportRow.created_at), func.max(ConsensusReportRow.created_at)
        ).where(ConsensusReportRow.instrument == SYMBOL)
    ).one()
    earliest = None
    if h4["bars"] >= engine.WINDOW and h1["first"]:
        h4_ts = db.scalars(
            select(CandleRow.ts)
            .where(
                CandleRow.instrument == SYMBOL,
                CandleRow.timeframe == "H4",
                CandleRow.provider == queries.primary_provider(),
                CandleRow.complete.is_(True),
                CandleRow.validation_status != "rejected",
            )
            .order_by(CandleRow.ts)
            .offset(engine.WINDOW - 1)
            .limit(1)
        ).first()
        earliest = max(h4_ts + engine.H4, datetime.fromisoformat(h1["first"])).isoformat()
    hist = _history(db)
    return {
        "provider": queries.primary_provider(),
        "H1": h1,
        "H4": h4,
        "events": {
            "count": ev[0],
            "first": ev[1].isoformat() if ev[1] else None,
            "last": ev[2].isoformat() if ev[2] else None,
        },
        "decisions": {
            "count": dec[0],
            "first": dec[1].isoformat() if dec[1] else None,
            "last": dec[2].isoformat() if dec[2] else None,
        },
        "rules_earliest_start": earliest,
        "history_loaded_at": hist.get("at"),
        "history_last": hist.get("last"),
        "history_bars_per_request": HISTORY_BARS,
    }


def options() -> dict:
    """What the page offers: signals, the editable settings with bounds, and the current values."""
    cur = runtime.effective()
    s = get_settings()

    def spec(k: str) -> dict:
        it = runtime.item(k)
        return {x: it[x] for x in ("key", "label", "help", "kind", "min", "max", "unit", "choices", "value")}

    return {
        "signals": [{"key": k, "description": v} for k, v in engine.SIGNALS.items()],
        "rules_settings": [spec(k) for k in RULES_SETTINGS],
        "replay_settings": [spec(k) for k in REPLAY_SETTINGS],
        "costs": {k: getattr(s, k) for k in COST_SETTINGS} | {"paper_min_qty_oz": s.paper_min_qty_oz},
        "starting_balance": s.paper_starting_balance,
        "current": {k: cur[k] for k in (*RULES_SETTINGS, *REPLAY_SETTINGS)},
    }


# ---------- validation ----------


def _day(v: Any, name: str) -> date:
    try:
        return date.fromisoformat(str(v))
    except ValueError as e:
        raise ValueError(f"{name} must be a date (YYYY-MM-DD)") from e


def validate(kind: str, body: dict) -> dict:
    """Normalised parameters, or ValueError with a message for the page."""
    if kind not in ("rules", "replay"):
        raise ValueError("kind must be 'rules' or 'replay'")
    allowed = RULES_SETTINGS if kind == "rules" else REPLAY_SETTINGS
    unknown = set(body) - {"signal", "start", "end", "starting_balance", "settings"}
    unknown |= {f"settings.{k}" for k in set(body.get("settings") or {}) - set(allowed)}
    if unknown:
        raise ValueError(f"unknown parameter(s): {', '.join(sorted(unknown))}")
    start, end = _day(body.get("start"), "start"), _day(body.get("end"), "end")
    if end < start:
        raise ValueError("the end date is before the start date")
    if (end - start).days > 3 * 366:
        raise ValueError("the period can be at most 3 years")
    current = runtime.effective()
    chosen = {}
    for k, v in (body.get("settings") or {}).items():
        try:
            chosen[k] = runtime.check(k, v, current | chosen)
        except ValueError as e:
            raise ValueError(f"{runtime.EDITABLE[k].label}: {e}") from e
    out = {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "settings": {k: chosen.get(k, current[k]) for k in allowed},
        "changed": sorted(k for k in chosen if chosen[k] != current[k]),
    }
    if kind == "rules":
        sig = body.get("signal", "h4_structure")
        if sig not in engine.SIGNALS:
            raise ValueError(f"signal must be one of {', '.join(engine.SIGNALS)}")
        bal = body.get("starting_balance", get_settings().paper_starting_balance)
        if isinstance(bal, bool) or not isinstance(bal, int | float) or not 100 <= bal <= 10_000_000:
            raise ValueError("starting balance must be between 100 and 10,000,000 USD")
        out |= {"signal": sig, "starting_balance": float(bal)}
    else:
        out["starting_balance"] = float(get_settings().paper_starting_balance)
    s = get_settings()
    out["costs"] = {k: getattr(s, k) for k in COST_SETTINGS} | {"paper_min_qty_oz": s.paper_min_qty_oz}
    out["fixed"] = {k: current[k] for k in RULES_SETTINGS if k not in out["settings"]}
    return out


# ---------- creating and running ----------


def _expire_stale(db: Session) -> None:
    for r in db.scalars(
        select(BacktestRunRow).where(
            BacktestRunRow.status.in_(("queued", "running")),
            BacktestRunRow.created_at < datetime.now(UTC) - STALE_AFTER,
        )
    ):
        r.status, r.error, r.finished_at = (
            "failed",
            "stopped: the worker did not finish it",
            datetime.now(UTC),
        )


def create(db: Session, kind: str, body: dict) -> BacktestRunRow:
    params = validate(kind, body)
    _expire_stale(db)
    if db.scalars(select(BacktestRunRow).where(BacktestRunRow.status.in_(("queued", "running")))).first():
        raise Busy("another backtest is still running; wait for it to finish")
    row = BacktestRunRow(kind=kind, status="queued", params=params)
    db.add(row)
    db.commit()
    return row


def _candles(db: Session, tf: str, since: datetime, until: datetime) -> list[CandleRow]:
    return list(
        db.scalars(
            select(CandleRow)
            .where(
                CandleRow.instrument == SYMBOL,
                CandleRow.timeframe == tf,
                CandleRow.provider == queries.primary_provider(),
                CandleRow.ts >= since,
                CandleRow.ts <= until,
                CandleRow.complete.is_(True),
                CandleRow.validation_status != "rejected",
            )
            .order_by(CandleRow.ts)
        )
    )


def _h1(db: Session, since: datetime, until: datetime) -> list[pe.Bar]:
    return [
        pe.Bar(r.ts, float(r.open), float(r.high), float(r.low), float(r.close))
        for r in _candles(db, "H1", since, until)
    ]


def _params(p: dict, settings: dict, start: datetime, end: datetime) -> engine.Params:
    c = p["costs"]
    return engine.Params(
        signal=p.get("signal", "h4_structure"),
        start=start,
        end=end,
        starting_balance=p["starting_balance"],
        risk_per_trade_pct=settings["risk_per_trade_pct"],
        stop_atr_multiple=settings["risk_stop_atr_multiple"],
        min_rr=settings["risk_min_rr"],
        event_blackout_hours=settings["risk_event_blackout_hours"],
        extreme_vol_percentile=95,
        max_hold_hours=settings["paper_max_hold_hours"],
        max_leverage=c["paper_max_leverage"],
        min_qty=c["paper_min_qty_oz"],
        order_ttl_minutes=c["paper_order_ttl_minutes"],
        costs=pe.Costs(
            spread=c["paper_spread_usd"],
            slippage=c["paper_slippage_usd"],
            commission_per_oz=c["paper_commission_per_oz"],
            swap_long_per_oz=c["paper_swap_long_per_oz"],
            swap_short_per_oz=c["paper_swap_short_per_oz"],
            latency_seconds=0,
            tp_trade_through=c["paper_tp_trade_through_usd"],
        ),
    )


def _period(p: dict) -> tuple[datetime, datetime]:
    start = datetime.combine(date.fromisoformat(p["start"]), time(0), UTC)
    end = datetime.combine(date.fromisoformat(p["end"]), time(23, 59, 59), UTC)
    return start, end


def _notes(kind: str) -> list[str]:
    common = [
        (
            "Historical simulation on stored prices. It is not a record of live or paper trading, and past results "
            "do not predict future ones."
        ),
        (
            "Exits are checked on H1 bars (the live paper account uses M5): when a stop and a target fall in the same "
            "hour, the stop is assumed."
        ),
        "Entries fill at the open of the first H1 bar after the decision, with the configured spread and slippage.",
    ]
    if kind == "rules":
        return [
            (
                "Directions come from a mechanical rule, not from the AI analysts or Claude, which cannot be replayed "
                "honestly on past dates."
            ),
            *common,
            "No Risk Officer rating and no data-quality gate: only stored, validated bars are used.",
        ]
    return [
        "The analysts' and Claude's judgements are the real stored ones; only the settings change.",
        *common,
    ]


def _run_rules(db: Session, p: dict) -> dict:
    start, end = _period(p)
    warmup = start - engine.H4 * (engine.WINDOW + 60)  # weekends: more calendar time than bars
    h4_rows = _candles(db, "H4", warmup, end)
    h1 = _h1(db, start, end + timedelta(days=30))
    if not h1:
        raise ValueError("no stored H1 bars in this period; load more history or choose a later start")
    idx = next((i for i, r in enumerate(h4_rows) if r.ts + engine.H4 >= start), None)
    if idx is None or idx < engine.WINDOW - 1:
        raise ValueError(
            f"a rules backtest needs {engine.WINDOW} stored H4 bars (about 50 trading days) before its start; "
            "choose a later start or load more history"
        )
    h4 = [
        ind.Bar(r.ts.isoformat(), float(r.open), float(r.high), float(r.low), float(r.close)) for r in h4_rows
    ]
    h4_ts = [r.ts for r in h4_rows]
    eff_start = max(start, h1[0].ts)
    eff_end = min(end, h1[-1].ts + timedelta(hours=1))
    events = sorted(
        db.scalars(
            select(EconomicEventRow.scheduled_at).where(
                EconomicEventRow.importance == "high",
                EconomicEventRow.scheduled_at >= eff_start - timedelta(hours=1),
                EconomicEventRow.scheduled_at <= eff_end + timedelta(days=8),
            )
        )
    )
    prm = _params(p, p["settings"], eff_start, eff_end)
    res = engine.run(h4, h4_ts, h1, events, prm)
    first_event = db.scalar(
        select(func.min(EconomicEventRow.scheduled_at)).where(EconomicEventRow.importance == "high")
    )
    warnings = []
    if first_event is None or first_event > eff_start:
        when = first_event.date().isoformat() if first_event else "never"
        warnings.append(
            f"High-impact events are stored only from {when}: the event blackout could not be applied before then."
        )
    if eff_start > start or eff_end < end:
        warnings.append(
            f"Stored H1 bars cover {eff_start.date()} to {eff_end.date()}, so the period was shortened to that."
        )
    return engine.report(res, prm, h1) | {
        "period": {"start": eff_start.isoformat(), "end": eff_end.isoformat()},
        "signal": {"key": prm.signal, "description": engine.SIGNALS[prm.signal]},
        "warnings": warnings,
        "notes": _notes("rules"),
    }


def _run_replay(db: Session, p: dict) -> dict:
    start, end = _period(p)
    rows = db.scalars(
        select(ConsensusReportRow)
        .where(
            ConsensusReportRow.instrument == SYMBOL,
            ConsensusReportRow.created_at >= start,
            ConsensusReportRow.created_at <= end,
        )
        .order_by(ConsensusReportRow.created_at)
    ).all()
    if not rows:
        raise ValueError("no stored team decisions in this period")
    decisions = [
        {
            "id": str(r.id),
            "created_at": r.created_at,
            "decision": r.decision,
            "approved": r.approved,
            "trade_plan": r.trade_plan,
            "inputs": r.inputs or {},
        }
        for r in rows
    ]
    h1 = _h1(db, rows[0].created_at - timedelta(hours=1), end + timedelta(days=30))
    current = runtime.effective()
    original = {k: current[k] for k in RULES_SETTINGS}
    replayed = original | {k: v for k, v in p["settings"].items() if k in original}
    overrides = {k: v for k, v in p["settings"].items() if v != current.get(k)}
    out = replay.run(
        decisions,
        overrides,
        h1,
        _params(p, replayed, start, end),
        _params(p, original, start, end),
    )
    warnings = []
    if not h1:
        warnings.append("No stored H1 bars cover these decisions: approvals could not be traded.")
    return out | {
        "period": {"start": start.isoformat(), "end": end.isoformat()},
        "overrides": overrides,
        "warnings": warnings,
        "notes": _notes("replay"),
    }


def execute(db: Session, run_id: str) -> dict:
    row = db.get(BacktestRunRow, run_id)
    if row is None or row.status != "queued":
        return {"skipped": True}
    row.status, row.started_at = "running", datetime.now(UTC)
    db.commit()
    try:
        result = (_run_rules if row.kind == "rules" else _run_replay)(db, row.params)
    except ValueError as e:
        db.rollback()
        row = db.get(BacktestRunRow, run_id)
        row.status, row.error, row.finished_at = "failed", str(e), datetime.now(UTC)
        db.commit()
        return {"ok": False, "error": str(e)}
    row.status, row.result, row.finished_at = "done", result, datetime.now(UTC)
    db.commit()
    return {"ok": True, "trades": len(result.get("trades", result.get("replayed", {}).get("trades", [])))}


def fail(db: Session, run_id: str, message: str) -> None:
    row = db.get(BacktestRunRow, run_id)
    if row is not None and row.status in ("queued", "running"):
        row.status, row.error, row.finished_at = "failed", message[:500], datetime.now(UTC)
        db.commit()


# ---------- reading ----------


def serialize(r: BacktestRunRow, full: bool = False) -> dict:
    out = {
        "id": str(r.id),
        "created_at": r.created_at.isoformat(),
        "kind": r.kind,
        "status": r.status,
        "params": r.params,
        "error": r.error,
        "started_at": r.started_at.isoformat() if r.started_at else None,
        "finished_at": r.finished_at.isoformat() if r.finished_at else None,
    }
    res = r.result or {}
    if r.kind == "rules" and res:
        out["headline"] = {
            "trades": res["summary"]["trades"],
            "return_pct": res["return_pct"],
            "max_drawdown_pct": res["drawdown"]["max_pct"],
        }
    elif res:
        out["headline"] = {
            "changed": res["changed"],
            "decisions": len(res["decisions"]),
            "original_return_pct": res["original"]["return_pct"],
            "replayed_return_pct": res["replayed"]["return_pct"],
        }
    if full:
        out["result"] = r.result
    return out


def runs(db: Session, limit: int = 30) -> list[dict]:
    return [
        serialize(r)
        for r in db.scalars(select(BacktestRunRow).order_by(desc(BacktestRunRow.created_at)).limit(limit))
    ]


# ---------- loading more history ----------


REQUEST_LOCK = timedelta(minutes=5)


def _history(db: Session) -> dict:
    row = db.get(AppSetting, HISTORY_KEY)
    return dict(row.value or {}) if row else {}


def _save_history(db: Session, val: dict) -> None:
    row = db.get(AppSetting, HISTORY_KEY)
    if row is None:
        db.add(AppSetting(key=HISTORY_KEY, value=val))
    else:
        row.value = val
    db.commit()


def history_allowed(db: Session) -> tuple[bool, str | None]:
    """A successful load can be repeated after 6 hours; a request is locked for 5 minutes while it runs."""
    h, now = _history(db), datetime.now(UTC)
    if h.get("at"):
        nxt = datetime.fromisoformat(h["at"]) + HISTORY_COOLDOWN
        if now < nxt:
            return (
                False,
                f"history was loaded at {h['at'][:16]} UTC; it can be loaded again after {nxt.isoformat()[:16]} UTC",
            )
    if h.get("requested_at") and now < datetime.fromisoformat(h["requested_at"]) + REQUEST_LOCK:
        return False, "a history load was requested in the last 5 minutes; wait for it to finish"
    return True, None


def mark_requested(db: Session) -> None:
    _save_history(db, _history(db) | {"requested_at": datetime.now(UTC).isoformat()})


def record_history(db: Session, result: dict) -> None:
    """Store the outcome; only a successful load starts the 6-hour wait."""
    h = _history(db) | {"last": result | {"finished_at": datetime.now(UTC).isoformat()}, "requested_at": None}
    if result.get("ok"):
        h["at"] = datetime.now(UTC).isoformat()
    _save_history(db, h)
