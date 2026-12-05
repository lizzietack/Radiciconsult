"""Checking judgements against the market, from stored data only.

Three kinds of judgement are scored, each once, when its horizon has passed:
* `judge`: Claude's verdict (BULLISH / BEARISH / NEUTRAL; NO_TRADE states no direction and is not scored);
* `team`: the team's proposal (the decision before any veto: BUY / SELL / NEUTRAL WAIT; NO_TRADE is not
  scored). Approved and vetoed proposals are both scored, so the dashboard can show whether vetoes helped;
* `analyst`: every valid analyst report, original and revised. Accuracy for the vote uses each analyst's
  final view per run (the revised one when there is one).

An outcome row is written once and never changed (append-only table). A judgement that cannot be scored
(no price stored near the time) gets an `unscorable` row with the reason, so it is not retried forever.
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.data import instruments, queries
from app.data.market_hours import is_open
from app.models import (
    AnalysisRunRow,
    AnalystReportRow,
    CandleRow,
    ConsensusReportRow,
    JudgeVerdictRow,
    PredictionOutcomeRow,
)
from app.predictions import horizons, scoring

LOOKBACK = timedelta(days=21)  # judgements older than the longest horizon plus slack are not looked for
TEAM_DIRECTION = {
    "STRONG_BUY": "bullish",
    "BUY": "bullish",
    "NEUTRAL_WAIT": "neutral",
    "SELL": "bearish",
    "STRONG_SELL": "bearish",
}
TF_MINUTES = {"M5": 5, "M15": 15, "H1": 60}


# ---------- what to score ----------


def candidates(db: Session, symbol: str, since: datetime) -> list[dict]:
    out = []
    judges = db.scalars(
        select(JudgeVerdictRow).where(
            JudgeVerdictRow.instrument == symbol,
            JudgeVerdictRow.status == "ok",
            JudgeVerdictRow.direction.in_(("BULLISH", "BEARISH", "NEUTRAL")),
            JudgeVerdictRow.created_at >= since,
        )
    ).all()
    horizon_by_run = {}
    for j in judges:
        label = (j.verdict or {}).get("horizon")
        if j.run_id:
            horizon_by_run[j.run_id] = label
        out.append(
            {
                "kind": "judge",
                "source_id": j.id,
                "run_id": j.run_id,
                "role": None,
                "stage": None,
                "direction": j.direction.lower(),
                "confidence": j.confidence,
                "horizon_label": label,
                "made_at": j.created_at,
            }
        )
    for c in db.scalars(
        select(ConsensusReportRow).where(
            ConsensusReportRow.instrument == symbol,
            ConsensusReportRow.pre_veto_decision.in_(tuple(TEAM_DIRECTION)),
            ConsensusReportRow.created_at >= since,
        )
    ).all():
        plan = c.trade_plan or {}
        label = plan.get("horizon") or horizon_by_run.get(c.run_id)
        out.append(
            {
                "kind": "team",
                "source_id": c.id,
                "run_id": c.run_id,
                "role": None,
                "stage": None,
                "direction": TEAM_DIRECTION[c.pre_veto_decision],
                "confidence": c.judge_confidence,
                "horizon_label": label,
                "made_at": c.created_at,
                "approved": c.approved,
                "decision": c.decision,
                "proposed": c.pre_veto_decision,
                "plan": {k: plan.get(k) for k in ("side", "stop", "target")} if plan.get("side") else None,
            }
        )
    for r in db.scalars(
        select(AnalystReportRow)
        .join(AnalysisRunRow, AnalysisRunRow.id == AnalystReportRow.run_id)
        .where(
            AnalysisRunRow.instrument == symbol,
            AnalystReportRow.status == "ok",
            AnalystReportRow.bias.in_(("bullish", "bearish", "neutral")),
            AnalystReportRow.created_at >= since,
        )
    ).all():
        out.append(
            {
                "kind": "analyst",
                "source_id": r.id,
                "run_id": r.run_id,
                "role": r.role,
                "stage": r.stage,
                "direction": r.bias,
                "confidence": r.confidence,
                "horizon_label": r.horizon,
                "made_at": r.created_at,
            }
        )
    for c in out:
        c["horizon"], c["check_at"] = horizons.check_at(c["made_at"], c["horizon_label"])
    return out


# ---------- prices ----------


def _bars(db: Session, symbol: str, tf: str, start: datetime, end: datetime) -> list[scoring.Bar]:
    rows = db.scalars(
        select(CandleRow)
        .where(
            CandleRow.instrument == symbol,
            CandleRow.timeframe == tf,
            CandleRow.provider == queries.primary_provider(symbol),
            CandleRow.complete.is_(True),
            CandleRow.validation_status != "rejected",
            CandleRow.ts >= start,
            CandleRow.ts < end,
        )
        .order_by(CandleRow.ts)
    ).all()
    return [scoring.Bar(r.ts, float(r.open), float(r.high), float(r.low), float(r.close)) for r in rows]


def price_at(db: Session, symbol: str, t: datetime) -> tuple[float, datetime] | None:
    """The close of the last complete bar that had ended by t (M5, else M15), and when it ended."""
    for tf in ("M5", "M15"):
        step = timedelta(minutes=TF_MINUTES[tf])
        bars = [b for b in _bars(db, symbol, tf, t - timedelta(days=4), t) if b.ts + step <= t]
        if bars:
            return bars[-1].close, bars[-1].ts + step
    return None


def path_bars(db: Session, symbol: str, start: datetime, end: datetime) -> list[scoring.Bar]:
    for tf in ("M5", "M15"):
        step = timedelta(minutes=TF_MINUTES[tf])
        bars = [b for b in _bars(db, symbol, tf, start, end) if b.ts + step <= end]
        if bars:
            return bars
    return []


# ---------- scoring ----------


def score_one(db: Session, symbol: str, c: dict, now: datetime) -> dict | None:
    """The outcome for one judgement, or None while it should wait (horizon not over, or data delayed)."""
    s = get_settings()
    if now < c["check_at"] + timedelta(minutes=s.prediction_settle_minutes):
        return None
    ac = instruments.get(symbol).asset_class
    base = {k: c.get(k) for k in ("kind", "source_id", "run_id", "role", "stage", "direction", "confidence")}
    base |= {
        "instrument": symbol,
        "horizon": c["horizon"],
        "horizon_label": c["horizon_label"],
        "made_at": c["made_at"],
        "check_at": c["check_at"],
        "approved": c.get("approved"),
    }
    giving_up = now > c["check_at"] + timedelta(hours=s.prediction_wait_hours)

    def unscorable(reason: str) -> dict | None:
        return base | {"status": "unscorable", "reason": reason} if giving_up else None

    ref = price_at(db, symbol, c["made_at"])
    if ref is None or (is_open(ac, c["made_at"]) and c["made_at"] - ref[1] > timedelta(hours=2)):
        return base | {"status": "unscorable", "reason": "no price stored near the time of the judgement"}
    out = price_at(db, symbol, c["check_at"])
    if out is None or (is_open(ac, c["check_at"]) and c["check_at"] - out[1] > timedelta(minutes=30)):
        return unscorable("no price stored near the end of the horizon")
    band = scoring.band(_bars(db, symbol, "H1", c["made_at"] - timedelta(hours=24), c["made_at"]))
    if band is None:
        return base | {
            "status": "unscorable",
            "reason": "too few hourly bars before the judgement to size the band",
        }
    move = round(out[0] - ref[0], 4)
    what = scoring.realized(move, band)
    row = base | {
        "status": "scored",
        "ref_price": ref[0],
        "outcome_price": out[0],
        "move": move,
        "band": band,
        "realized": what,
        "correct": scoring.is_correct(c["direction"], what),
        "details": {"ref_price_at": ref[1].isoformat(), "outcome_price_at": out[1].isoformat()},
    }
    plan = c.get("plan")
    if plan and plan.get("stop") is not None:
        row |= {
            "plan_side": plan["side"],
            "stop": plan["stop"],
            "target": plan.get("target"),
            "path_hit": scoring.path(
                plan["side"],
                float(plan["stop"]),
                plan.get("target"),
                path_bars(db, symbol, c["made_at"], c["check_at"]),
            ),
        }
        row["details"] |= {"decision": c.get("decision"), "proposed": c.get("proposed")}
    return row


def score_due(db: Session, symbol: str = "XAUUSD", now: datetime | None = None) -> dict:
    now = now or datetime.now(UTC)
    done = set(
        db.scalars(
            select(PredictionOutcomeRow.source_id).where(
                PredictionOutcomeRow.instrument == symbol, PredictionOutcomeRow.made_at >= now - LOOKBACK
            )
        ).all()
    )
    counts = {"scored": 0, "unscorable": 0, "waiting": 0}
    for c in candidates(db, symbol, now - LOOKBACK):
        if c["source_id"] in done:
            continue
        r = score_one(db, symbol, c, now)
        if r is None:
            counts["waiting"] += 1
            continue
        db.add(PredictionOutcomeRow(**r, scored_at=now))
        counts[r["status"]] += 1
    db.commit()
    return counts


# ---------- track records ----------


def _final_analyst_rows(rows: list[PredictionOutcomeRow]) -> list[PredictionOutcomeRow]:
    """One per run and analyst: the revised view when there is one, otherwise the original."""
    best: dict = {}
    for r in rows:
        k = (r.run_id, r.role)
        if k not in best or (r.stage == "revised" and best[k].stage != "revised"):
            best[k] = r
    return list(best.values())


def track_record(db: Session, symbol: str, as_of: datetime | None = None) -> dict[str, dict]:
    """Each analyst's scored final views known by as_of: {role: {hits, n, brier}}."""
    q = select(PredictionOutcomeRow).where(
        PredictionOutcomeRow.instrument == symbol,
        PredictionOutcomeRow.kind == "analyst",
        PredictionOutcomeRow.status == "scored",
    )
    if as_of is not None:
        q = q.where(PredictionOutcomeRow.scored_at <= as_of)
    out: dict[str, dict] = {}
    by_role: dict[str, list] = {}
    for r in _final_analyst_rows(db.scalars(q).all()):
        by_role.setdefault(r.role, []).append(r)
    for role, rows in by_role.items():
        out[role] = {
            "hits": sum(1 for r in rows if r.correct),
            "n": len(rows),
            "brier": scoring.brier([(r.confidence, bool(r.correct)) for r in rows]),
        }
    return out


def ballot_inputs(record: dict | None) -> tuple[dict, dict]:
    """(reliability, calibration) for a ballot. Until an analyst has PREDICTION_MIN_OUTCOMES scored views, the
    neutral defaults are used, so a handful of lucky or unlucky calls cannot move the weights."""
    m = get_settings().prediction_min_outcomes
    if not record or record["n"] < m:
        return {"hits": 0, "n": 0}, {"score": 1.0, "n": 0}
    cal = max(0.1, round(1 - (record["brier"] or 0.25), 4))
    return {"hits": record["hits"], "n": record["n"]}, {"score": cal, "n": record["n"]}


# ---------- views ----------


def serialize(r: PredictionOutcomeRow) -> dict:
    f = lambda x: None if x is None else float(x)
    return {
        "id": str(r.id),
        "kind": r.kind,
        "source_id": str(r.source_id),
        "run_id": str(r.run_id) if r.run_id else None,
        "role": r.role,
        "stage": r.stage,
        "direction": r.direction,
        "confidence": r.confidence,
        "horizon": r.horizon,
        "horizon_label": r.horizon_label,
        "made_at": r.made_at.isoformat(),
        "check_at": r.check_at.isoformat(),
        "status": r.status,
        "reason": r.reason,
        "ref_price": f(r.ref_price),
        "outcome_price": f(r.outcome_price),
        "move": f(r.move),
        "band": f(r.band),
        "realized": r.realized,
        "correct": r.correct,
        "approved": r.approved,
        "plan_side": r.plan_side,
        "stop": f(r.stop),
        "target": f(r.target),
        "path_hit": r.path_hit,
        "scored_at": r.scored_at.isoformat(),
    }


def _stats(rows: list[PredictionOutcomeRow], with_calibration: bool = True) -> dict:
    scored = [r for r in rows if r.status == "scored"]
    pairs = [(r.confidence, bool(r.correct)) for r in scored]
    hits = sum(1 for r in scored if r.correct)
    by_h = {}
    for h in horizons.HORIZONS:
        sel = [r for r in scored if r.horizon == h]
        if sel:
            by_h[h] = {
                "n": len(sel),
                "hit_rate_pct": round(sum(1 for r in sel if r.correct) / len(sel) * 100, 1),
            }
    by_dir = {}
    for d in ("bullish", "bearish", "neutral"):
        sel = [r for r in scored if r.direction == d]
        if sel:
            by_dir[d] = {
                "n": len(sel),
                "hit_rate_pct": round(sum(1 for r in sel if r.correct) / len(sel) * 100, 1),
            }
    out = {
        "scored": len(scored),
        "unscorable": len(rows) - len(scored),
        "hits": hits,
        "hit_rate_pct": round(hits / len(scored) * 100, 1) if scored else None,
        "by_horizon": by_h,
        "by_direction": by_dir,
    }
    if with_calibration:
        out |= {"brier": scoring.brier(pairs), "calibration": scoring.calibration_bins(pairs)}
    return out


def summary(db: Session, symbol: str = "XAUUSD", recent: int = 50) -> dict:
    now = datetime.now(UTC)
    rows = db.scalars(select(PredictionOutcomeRow).where(PredictionOutcomeRow.instrument == symbol)).all()
    judge = [r for r in rows if r.kind == "judge"]
    team = [r for r in rows if r.kind == "team"]
    analysts = _final_analyst_rows([r for r in rows if r.kind == "analyst"])
    roles = sorted({r.role for r in analysts})
    m = get_settings().prediction_min_outcomes

    def paths(sel):
        out = {"target": 0, "stop": 0, "neither": 0}
        for r in sel:
            if r.path_hit:
                out[r.path_hit] += 1
        return out

    done = {r.source_id for r in rows}
    pending = sorted(
        (c for c in candidates(db, symbol, now - LOOKBACK) if c["source_id"] not in done),
        key=lambda c: c["check_at"],
    )
    return {
        "instrument": symbol,
        "min_outcomes_for_weights": m,
        "claude": _stats(judge),
        "team": _stats(team, with_calibration=False)
        | {
            "approved": _stats([r for r in team if r.approved], with_calibration=False)
            | {"path": paths([r for r in team if r.approved])},
            "vetoed_or_blocked": _stats([r for r in team if not r.approved], with_calibration=False)
            | {"path": paths([r for r in team if not r.approved])},
        },
        "analysts": {
            role: _stats([r for r in analysts if r.role == role])
            | {"weights_use_record": sum(1 for r in analysts if r.role == role and r.status == "scored") >= m}
            for role in roles
        },
        "pending": {
            "count": len(pending),
            "next": [
                {
                    "kind": c["kind"],
                    "role": c["role"],
                    "direction": c["direction"],
                    "horizon": c["horizon"],
                    "made_at": c["made_at"].isoformat(),
                    "check_at": c["check_at"].isoformat(),
                }
                for c in pending
                if c["kind"] != "analyst"
            ][:10],
        },
        "recent": [serialize(r) for r in sorted(rows, key=lambda r: r.check_at, reverse=True)[:recent]],
    }
