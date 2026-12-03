"""One analyst-team run: snapshot -> evidence -> 7 independent specialists -> Risk Officer -> Strategist
-> Claude's verdict. Every report is stored as soon as it exists.

Independence: each specialist sees only the evidence catalogue, never another analyst's report. The Risk
Officer then reviews what the specialists propose, and the Strategist reads all eight.
Debate, reassessment, weighted voting and the enforced veto are Phase 4.
"""

import contextlib
import json
import logging
import time
from datetime import UTC, datetime

import redis
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents import analyst, judge, strategist
from app.agents.roles import RISK_OFFICER, SPECIALISTS, Role
from app.analysis import evidence
from app.core.config import get_settings
from app.data import snapshot
from app.llm.router import Router, assigned_model
from app.models import AnalysisRunRow, AnalystReportRow, JudgeVerdictRow, ModelUsageRow

log = logging.getLogger(__name__)
BUSY_KEY = "hq:busy:agents"


def _progress(run_id, step: int, role: str) -> None:
    """Tell the dashboard the agents worker is busy (it cannot answer heartbeats during a run)."""
    s = get_settings()
    with contextlib.suppress(redis.RedisError):
        redis.Redis.from_url(s.redis_url, socket_timeout=2).set(
            BUSY_KEY,
            json.dumps(
                {
                    "task": "analyst run",
                    "run_id": str(run_id),
                    "step": step,
                    "of": 9,
                    "role": role,
                    "at": datetime.now(UTC).isoformat(),
                }
            ),
            ex=int(s.llm_local_timeout_seconds * 2 + 120),
        )


def is_busy() -> bool:
    """True while a run is publishing progress (the key expires if the worker dies)."""
    try:
        return bool(redis.Redis.from_url(get_settings().redis_url, socket_timeout=2).exists(BUSY_KEY))
    except redis.RedisError:
        return True  # cannot tell: do not start a second run


def idle() -> None:
    with contextlib.suppress(redis.RedisError):
        redis.Redis.from_url(get_settings().redis_url, socket_timeout=2).delete(BUSY_KEY)


REPORT_FIELDS = {c.key for c in AnalystReportRow.__table__.columns} - {"id", "run_id", "created_at"}


def _store(db: Session, run: AnalysisRunRow, rep: dict) -> dict:
    row = AnalystReportRow(run_id=run.id, **{k: v for k, v in rep.items() if k in REPORT_FIELDS})
    db.add(row)
    db.commit()
    db.refresh(row)
    return serialize_report(row)


def _out_of_time(role: Role, minutes: int) -> dict:
    return {
        "role": role.key,
        "status": "withdrawn",
        "bias": "withdrawn",
        "summary": f"Not run: the run's {minutes}-minute time budget was used up",
        "error": "time_budget_exhausted",
    }


def judge_view(reports: list[dict], risk: dict) -> list[dict]:
    """What Claude reads: each report with the cited facts' statements, plus the deterministic risk."""
    out = []
    for r in reports:
        if r["status"] != "ok":
            out.append({"role": r["role"], "status": "withdrawn", "reason": r["summary"][:300]})
            continue
        v = {
            "role": r["role"],
            "bias": r["bias"],
            "confidence": r["confidence"],
            "timeframe": r["timeframe"],
            "horizon": r["horizon"],
            "summary": r["summary"],
            "supporting": [
                f"[{c['evidence_id']}] {c['statement']} -- {c['why']}" for c in r["supporting_evidence"]
            ],
            "opposing": [
                f"[{c['evidence_id']}] {c['statement']} -- {c['why']}" for c in r["opposing_evidence"]
            ],
            "invalidation": r["invalidation"],
            "hypotheses": r["hypotheses"],
            "model": r["served_model"],
        }
        if r["role"] == "strategist":
            v |= {
                k: r["extra"].get(k) for k in ("consensus_strength", "disagreements", "challenges", "tally")
            }
        if r["role"] == "risk":
            v |= {"assessment": r["extra"].get("assessment"), "risk_engine": risk}
        out.append(v)
    return out


def run(
    db: Session,
    symbol: str,
    trigger: str = "manual",
    router: Router | None = None,
    judge_client=None,
    with_judge: bool = True,
) -> dict:
    s = get_settings()
    t0 = time.monotonic()
    snap = snapshot.build(db, symbol)
    cfg = {
        "models": {r.key: assigned_model(r.key) for r in (*SPECIALISTS, RISK_OFFICER)}
        | {"strategist": assigned_model("strategist")},
        "fallbacks": s.llm_fallback_models,
        "cloud_llm_enabled": s.cloud_llm_enabled,
        "risk_rules": {
            "min_rr": s.risk_min_rr,
            "stop_atr_multiple": s.risk_stop_atr_multiple,
            "event_blackout_hours": s.risk_event_blackout_hours,
            "risk_per_trade_pct": s.risk_per_trade_pct,
            "reference_equity": s.paper_reference_equity,
        },
    }
    run_row = AnalysisRunRow(
        instrument=symbol, snapshot_id=snap.id, status="running", trigger=trigger, config=cfg
    )
    db.add(run_row)
    db.commit()
    db.refresh(run_row)

    if snap.validation_status == "rejected":
        reason = ", ".join(snap.data_quality.get("blocking", []))
        run_row.status, run_row.error, run_row.finished_at = (
            "aborted",
            f"snapshot rejected: {reason}",
            datetime.now(UTC),
        )
        db.commit()
        verdict = (
            judge.judge(db, symbol, snap=snap, run_id=run_row.id, client=judge_client).as_dict()
            if with_judge
            else None
        )
        if verdict and verdict.get("verdict_id"):
            run_row.judge_verdict_id = verdict["verdict_id"]
            db.commit()
        return {"run_id": str(run_row.id), "status": "aborted", "detail": reason, "judge": verdict}

    cat = evidence.build(db, snap)
    run_row.evidence = {"facts": [f.as_dict() for f in cat.facts.values()], "gaps": cat.gaps}
    run_row.risk = cat.computed.get("risk", {})
    db.commit()

    router = router or Router(db, run_id=run_row.id)
    router.run_id = run_row.id
    budget = s.analysis_max_minutes * 60
    reports: list[dict] = []
    for i, role in enumerate(SPECIALISTS, 1):
        _progress(run_row.id, i, role.key)
        rep = (
            _out_of_time(role, s.analysis_max_minutes)
            if time.monotonic() - t0 > budget
            else analyst.analyse(role, cat, router)
        )
        reports.append(_store(db, run_row, rep))
        log.info("analyst_report", extra={"role": role.key, "status": rep["status"], "bias": rep["bias"]})

    _progress(run_row.id, 8, RISK_OFFICER.key)
    if time.monotonic() - t0 > budget:
        risk_rep = _out_of_time(RISK_OFFICER, s.analysis_max_minutes)
    else:
        ctx = f"\n<specialist_reports>\n{analyst.peer_summary(reports)}\n</specialist_reports>\n"
        risk_rep = analyst.analyse(RISK_OFFICER, cat, router, context=ctx)
    risk_rep.setdefault("extra", {})["risk_engine"] = cat.computed.get("risk", {})
    reports.append(_store(db, run_row, risk_rep))

    _progress(run_row.id, 9, "strategist")
    if time.monotonic() - t0 > budget:
        strat_rep = _out_of_time(strategist.STRATEGIST, s.analysis_max_minutes)
        t = strategist.tally(reports)
    else:
        strat_rep, t = strategist.synthesise(reports, cat, router)
    reports.append(_store(db, run_row, strat_rep))

    ok = [r for r in reports if r["status"] == "ok"]
    run_row.tally = t
    run_row.status = "completed" if len(ok) == len(reports) else "degraded" if ok else "failed"
    run_row.finished_at = datetime.now(UTC)
    db.commit()
    idle()

    verdict = None
    if with_judge:
        verdict = judge.judge(
            db,
            symbol,
            analyst_reports=judge_view(reports, cat.computed.get("risk", {})),
            snap=snap,
            run_id=run_row.id,
            client=judge_client,
            team_status=run_row.status,
        ).as_dict()
        if verdict.get("verdict_id"):
            run_row.judge_verdict_id = verdict["verdict_id"]
            db.commit()
    return {
        "run_id": str(run_row.id),
        "status": run_row.status,
        "tally": t["counts"],
        "minutes": round((time.monotonic() - t0) / 60, 1),
        "judge": verdict,
    }


# ---------- read side ----------


def serialize_report(r: AnalystReportRow) -> dict:
    return {
        "id": str(r.id),
        "role": r.role,
        "stage": r.stage,
        "status": r.status,
        "bias": r.bias,
        "confidence": r.confidence,
        "timeframe": r.timeframe,
        "horizon": r.horizon,
        "summary": r.summary,
        "supporting_evidence": r.supporting_evidence,
        "opposing_evidence": r.opposing_evidence,
        "evidence_ids": r.evidence_ids,
        "key_levels": r.key_levels,
        "expected_conditions": r.expected_conditions,
        "invalidation": r.invalidation,
        "hypotheses": r.hypotheses,
        "data_sources": r.data_sources,
        "extra": r.extra,
        "model_id": r.model_id,
        "served_model": r.served_model,
        "attempts": r.attempts,
        "error": r.error,
        "created_at": r.created_at.isoformat(),
    }


def serialize_run(db: Session, run_row: AnalysisRunRow, with_evidence: bool = False) -> dict:
    from app.agents.roles import ALL_ROLES

    order = {r.key: i for i, r in enumerate(ALL_ROLES)}
    reps = db.scalars(select(AnalystReportRow).where(AnalystReportRow.run_id == run_row.id)).all()
    usage = db.scalars(select(ModelUsageRow).where(ModelUsageRow.run_id == run_row.id)).all()
    verdict = db.get(JudgeVerdictRow, run_row.judge_verdict_id) if run_row.judge_verdict_id else None
    out = {
        "id": str(run_row.id),
        "instrument": run_row.instrument,
        "snapshot_id": str(run_row.snapshot_id),
        "started_at": run_row.started_at.isoformat(),
        "finished_at": run_row.finished_at.isoformat() if run_row.finished_at else None,
        "status": run_row.status,
        "trigger": run_row.trigger,
        "config": run_row.config,
        "risk": run_row.risk,
        "tally": run_row.tally,
        "error": run_row.error,
        "reports": sorted((serialize_report(r) for r in reps), key=lambda r: order.get(r["role"], 99)),
        "usage": {
            "calls": len(usage),
            "tokens_in": sum(u.tokens_in for u in usage),
            "tokens_out": sum(u.tokens_out for u in usage),
            "seconds": round(sum(u.latency_ms or 0 for u in usage) / 1000, 1),
            "est_cost_usd": float(sum(u.est_cost_usd for u in usage)),
            "failures": sum(u.outcome != "ok" for u in usage),
        },
        "judge_verdict": judge.serialize(verdict) if verdict else None,
        "evidence_count": len(run_row.evidence.get("facts", [])),
    }
    if with_evidence:
        out["evidence"] = run_row.evidence
    return out


def latest_run(db: Session, symbol: str) -> AnalysisRunRow | None:
    return db.scalars(
        select(AnalysisRunRow)
        .where(AnalysisRunRow.instrument == symbol)
        .order_by(AnalysisRunRow.started_at.desc())
        .limit(1)
    ).first()
