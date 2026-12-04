"""Analyst team runs and the model registry / usage."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents import monitor, team
from app.agents.roles import ALL_ROLES
from app.core.config import get_settings
from app.data import instruments
from app.db.session import get_db
from app.llm import registry, router
from app.models import AnalysisRunRow, ConsensusReportRow, ModelUsageRow
from app.workers.celery_app import celery_app

api = APIRouter(tags=["analysis"])
DbDep = Annotated[Session, Depends(get_db)]


def _symbol(symbol: str) -> str:
    try:
        return instruments.get(symbol).symbol
    except ValueError as e:
        raise HTTPException(404, str(e)) from e


def _team_config() -> dict:
    s = get_settings()
    reg = registry.load()
    roles = []
    for r in ALL_ROLES:
        mid = router.assigned_model(r.key)
        spec = reg.get(mid)
        roles.append(
            {
                "role": r.key,
                "title": r.title,
                "model_id": mid,
                "model": spec.model if spec else None,
                "local": spec.local if spec else None,
                "usable": router.usable(spec, mid) is None,
                "problem": router.usable(spec, mid),
            }
        )
    return {
        "enabled": s.analyst_team_enabled,
        "interval_minutes": s.analysis_interval_minutes,
        "max_minutes": s.analysis_max_minutes,
        "cloud_llm_enabled": s.cloud_llm_enabled,
        "fallbacks": s.llm_fallback_models,
        "roles": roles,
    }


@api.get("/analysis/{symbol}/latest")
def latest(symbol: str, db: DbDep) -> dict:
    row = team.latest_run(db, _symbol(symbol))
    return {"team": _team_config(), "run": team.serialize_run(db, row) if row else None}


@api.get("/analysis/{symbol}/runs")
def runs(symbol: str, db: DbDep, limit: Annotated[int, Query(ge=1, le=100)] = 20) -> list[dict]:
    rows = db.scalars(
        select(AnalysisRunRow)
        .where(AnalysisRunRow.instrument == _symbol(symbol))
        .order_by(AnalysisRunRow.started_at.desc())
        .limit(limit)
    ).all()
    return [
        {
            "id": str(r.id),
            "started_at": r.started_at.isoformat(),
            "finished_at": r.finished_at.isoformat() if r.finished_at else None,
            "status": r.status,
            "trigger": r.trigger,
            "tally": (r.tally or {}).get("counts"),
            "judge_verdict_id": str(r.judge_verdict_id) if r.judge_verdict_id else None,
        }
        for r in rows
    ]


@api.get("/analysis/{symbol}/monitor")
def monitor_runs(symbol: str, db: DbDep, limit: Annotated[int, Query(ge=1, le=100)] = 30) -> dict:
    """Analyst monitoring: recent runs with decisions, positions before/after the debate, failures,
    fallbacks and cost; the schedule; today's spend."""
    return monitor.monitor(db, _symbol(symbol), limit)


@api.get("/analysis/runs/{run_id}")
def run_detail(run_id: str, db: DbDep) -> dict:
    try:
        row = db.get(AnalysisRunRow, uuid.UUID(run_id))
    except ValueError:
        row = None
    if row is None:
        raise HTTPException(404, "run not found")
    return team.serialize_run(db, row, with_evidence=True)


@api.get("/consensus/{symbol}/latest")
def consensus_latest(symbol: str, db: DbDep) -> dict:
    """The latest decision with its votes, plus the run's debate (for the Consensus Centre and Debate Room)."""
    sym = _symbol(symbol)
    c = db.scalars(
        select(ConsensusReportRow)
        .where(ConsensusReportRow.instrument == sym)
        .order_by(ConsensusReportRow.created_at.desc())
        .limit(1)
    ).first()
    if c is None:
        return {"consensus": None, "run": None}
    run = db.get(AnalysisRunRow, c.run_id)
    return {"consensus": team.serialize_consensus(db, c), "run": team.serialize_run(db, run)}


@api.get("/consensus/{symbol}/history")
def consensus_history(symbol: str, db: DbDep, limit: Annotated[int, Query(ge=1, le=200)] = 30) -> list[dict]:
    """Recent decisions, newest first, marking where the decision changed."""
    rows = db.scalars(
        select(ConsensusReportRow)
        .where(ConsensusReportRow.instrument == _symbol(symbol))
        .order_by(ConsensusReportRow.created_at.desc())
        .limit(limit)
    ).all()
    out = []
    for i, c in enumerate(rows):
        prev = rows[i + 1].decision if i + 1 < len(rows) else None
        out.append(
            {
                "id": str(c.id),
                "run_id": str(c.run_id),
                "created_at": c.created_at.isoformat(),
                "decision": c.decision,
                "pre_veto_decision": c.pre_veto_decision,
                "judge_direction": c.judge_direction,
                "weighted_score": c.weighted_score,
                "disagreement": c.disagreement,
                "risk_status": c.risk_status,
                "changed": prev is not None and prev != c.decision,
            }
        )
    return out


@api.get("/consensus/verify/{consensus_id}")
def consensus_verify(consensus_id: str, db: DbDep) -> dict:
    """Recompute a stored decision from its stored inputs: the result must match exactly."""
    try:
        c = db.get(ConsensusReportRow, uuid.UUID(consensus_id))
    except ValueError:
        c = None
    if c is None:
        raise HTTPException(404, "consensus report not found")
    return team.verify_consensus(db, c)


@api.post("/analysis/{symbol}")
def request_run(symbol: str) -> dict:
    """Queue a full run now (analysts, debate, vote, Claude's verdict, risk review). Poll /sync/result/{task_id}."""
    sym = _symbol(symbol)
    t = celery_app.send_task("hq.agents.analyse", kwargs={"symbol": sym})
    return {"task_id": t.id, "instrument": sym}


@api.get("/llm/models")
def models() -> dict:
    s = get_settings()
    installed: set[str] | None = None
    try:
        r = httpx.get(f"{s.ollama_base_url}/api/tags", timeout=s.ollama_timeout_seconds)
        installed = {m.get("name") for m in r.json().get("models", [])}
    except (httpx.HTTPError, ValueError):
        installed = None
    out = []
    for spec in registry.load().values():
        m = spec.public()
        m["usable"] = router.usable(spec, spec.id) is None
        m["problem"] = router.usable(spec, spec.id)
        if spec.provider == "ollama":
            m["installed"] = None if installed is None else spec.model in installed
        out.append(m)
    return {"models": out, "ollama_reachable": installed is not None, "team": _team_config()}


@api.get("/llm/usage")
def usage(db: DbDep, hours: Annotated[int, Query(ge=1, le=24 * 31)] = 24) -> dict:
    since = datetime.now(UTC) - timedelta(hours=hours)
    rows = db.execute(
        select(
            ModelUsageRow.model_id,
            ModelUsageRow.role,
            ModelUsageRow.outcome,
            func.count(),
            func.sum(ModelUsageRow.tokens_in),
            func.sum(ModelUsageRow.tokens_out),
            func.avg(ModelUsageRow.latency_ms),
            func.sum(ModelUsageRow.est_cost_usd),
        )
        .where(ModelUsageRow.created_at >= since)
        .group_by(ModelUsageRow.model_id, ModelUsageRow.role, ModelUsageRow.outcome)
        .order_by(ModelUsageRow.model_id, ModelUsageRow.role)
    ).all()
    items = [
        {
            "model_id": m,
            "role": role,
            "outcome": o,
            "calls": n,
            "tokens_in": int(ti or 0),
            "tokens_out": int(to or 0),
            "avg_latency_ms": int(lat) if lat is not None else None,
            "est_cost_usd": float(c or 0),
        }
        for m, role, o, n, ti, to, lat, c in rows
    ]
    return {
        "hours": hours,
        "items": items,
        "total_cost_usd": round(sum(i["est_cost_usd"] for i in items), 4),
        "total_calls": sum(i["calls"] for i in items),
    }
