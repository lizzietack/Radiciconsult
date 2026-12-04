"""Analyst monitoring (Phase 5): one row per run with its decision, each analyst's position before and
after the debate, failures, fallbacks and cost. Read-only; everything comes from stored rows."""

import uuid
from collections import defaultdict
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents.roles import ALL_ROLES
from app.core.config import get_settings
from app.data import instruments
from app.data.market_hours import is_open
from app.llm import router
from app.models import (
    AnalysisRunRow,
    AnalystReportRow,
    ConsensusReportRow,
    DebateMessageRow,
    ModelUsageRow,
)

ROLE_KEYS = [r.key for r in ALL_ROLES]


def _pos(r: AnalystReportRow) -> dict:
    return {"bias": r.bias, "confidence": r.confidence, "status": r.status}


def runs(db: Session, symbol: str, limit: int = 30) -> list[dict]:
    rows = db.scalars(
        select(AnalysisRunRow)
        .where(AnalysisRunRow.instrument == symbol)
        .order_by(AnalysisRunRow.started_at.desc())
        .limit(limit)
    ).all()
    ids = [r.id for r in rows]
    if not ids:
        return []

    reports: dict[uuid.UUID, list[AnalystReportRow]] = defaultdict(list)
    for rep in db.scalars(select(AnalystReportRow).where(AnalystReportRow.run_id.in_(ids))).all():
        reports[rep.run_id].append(rep)
    cons = {
        c.run_id: c
        for c in db.scalars(select(ConsensusReportRow).where(ConsensusReportRow.run_id.in_(ids))).all()
    }
    msgs = dict(
        db.execute(
            select(DebateMessageRow.run_id, func.count())
            .where(DebateMessageRow.run_id.in_(ids))
            .group_by(DebateMessageRow.run_id)
        ).all()
    )
    usage: dict[uuid.UUID, dict] = {}
    for run_id, n, failed, cost in db.execute(
        select(
            ModelUsageRow.run_id,
            func.count(),
            func.count().filter(ModelUsageRow.outcome != "ok"),
            func.sum(ModelUsageRow.est_cost_usd),
        )
        .where(ModelUsageRow.run_id.in_(ids))
        .group_by(ModelUsageRow.run_id)
    ).all():
        usage[run_id] = {"calls": n, "failed_calls": failed, "cost_usd": round(float(cost or 0), 4)}

    out = []
    for r in rows:
        positions: dict[str, dict] = {}
        fallbacks = []
        for rep in reports.get(r.id, []):
            p = positions.setdefault(rep.role, {"original": None, "final": None, "decision": None})
            if rep.stage == "revised":
                p["final"], p["decision"] = _pos(rep), (rep.extra or {}).get("decision")
            else:
                p["original"] = _pos(rep)
            if rep.status == "ok" and rep.model_id and rep.model_id != router.assigned_model(rep.role):
                fallbacks.append(
                    f"{rep.role}{' (revised)' if rep.stage == 'revised' else ''}: {rep.model_id}"
                )
        for p in positions.values():
            p["final"] = p["final"] or p["original"]
        c = cons.get(r.id)
        d = r.debate or {}
        failed_turns = [t for t in d.get("turns", []) if not t.get("ok")]
        not_reassessed = [x for x in d.get("reassessment", []) if not x.get("ok")]
        out.append(
            {
                "id": str(r.id),
                "started_at": r.started_at.isoformat(),
                "finished_at": r.finished_at.isoformat() if r.finished_at else None,
                "minutes": round((r.finished_at - r.started_at).total_seconds() / 60, 1)
                if r.finished_at
                else None,
                "status": r.status,
                "trigger": r.trigger,
                "error": r.error,
                "counts": (r.tally or {}).get("counts"),
                "decision": c.decision if c else None,
                "pre_veto_decision": c.pre_veto_decision if c else None,
                "judge_direction": c.judge_direction if c else None,
                "judge_confidence": c.judge_confidence if c else None,
                "weighted_score": c.weighted_score if c else None,
                "risk_status": c.risk_status if c else None,
                "debate": {
                    "held": bool(d.get("held")),
                    "rounds": d.get("rounds", 0),
                    "messages": msgs.get(r.id, 0),
                    "failed_turns": len(failed_turns),
                    "not_reassessed": len(not_reassessed),
                },
                "withdrawn": sorted(
                    rep.role for rep in reports.get(r.id, []) if rep.stage != "revised" and rep.status != "ok"
                ),
                "fallbacks": fallbacks,
                "usage": usage.get(r.id, {"calls": 0, "failed_calls": 0, "cost_usd": 0.0}),
                "positions": positions,
            }
        )
    return out


def schedule(db: Session, symbol: str) -> dict:
    """When the next scheduled run is due. Celery beat keeps its own timer, so this is an estimate from
    the last scheduled run (the timer also restarts whenever the scheduler restarts)."""
    s = get_settings()
    every = s.analysis_interval_minutes if s.analyst_team_enabled else 0
    last = db.scalars(
        select(AnalysisRunRow.started_at)
        .where(AnalysisRunRow.instrument == symbol, AnalysisRunRow.trigger == "scheduled")
        .order_by(AnalysisRunRow.started_at.desc())
        .limit(1)
    ).first()
    now = datetime.now(UTC)
    nxt = None
    if every and last:
        nxt = last + timedelta(minutes=every)
        while nxt < now:
            nxt += timedelta(minutes=every)
    return {
        "interval_minutes": every,
        "last_scheduled_at": last.isoformat() if last else None,
        "next_estimate": nxt.isoformat() if nxt else None,
        "market_open": is_open(instruments.get(symbol).asset_class, now),
    }


def today(db: Session, symbol: str) -> dict:
    """Spend and runs since 00:00 UTC (= Africa/Accra midnight)."""
    start = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    calls, cost = db.execute(
        select(func.count(), func.sum(ModelUsageRow.est_cost_usd)).where(ModelUsageRow.created_at >= start)
    ).one()
    n_runs = db.scalar(
        select(func.count())
        .select_from(AnalysisRunRow)
        .where(AnalysisRunRow.instrument == symbol, AnalysisRunRow.started_at >= start)
    )
    return {
        "since": start.isoformat(),
        "calls": calls,
        "cost_usd": round(float(cost or 0), 4),
        "runs": n_runs,
    }


def monitor(db: Session, symbol: str, limit: int = 30) -> dict:
    return {
        "roles": ROLE_KEYS,
        "runs": runs(db, symbol, limit),
        "schedule": schedule(db, symbol),
        "today": today(db, symbol),
    }
