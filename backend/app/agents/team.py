"""Analyst-team runs: the entry point (the workflow itself is app/agents/graph.py) and the read side.

Independence: each specialist sees only the evidence catalogue, never another analyst's report. The Risk
Officer then reviews what the specialists propose, and the Strategist reads all eight.
Then the debate, reassessment, weighted vote, Claude's verdict and the risk review (Phase 4).
"""

import contextlib
import json
import logging
import time
from datetime import UTC, datetime

import redis
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents import judge
from app.agents.roles import Role
from app.core.config import get_settings
from app.llm.router import Router
from app.models import (
    AnalysisRunRow,
    AnalystReportRow,
    ConsensusReportRow,
    DebateMessageRow,
    JudgeVerdictRow,
    ModelUsageRow,
    VoteRow,
)

log = logging.getLogger(__name__)
BUSY_KEY = "hq:busy:agents"


def _progress(run_id, stage: str) -> None:
    """Tell the dashboard the agents worker is busy (it cannot answer heartbeats during a run)."""
    s = get_settings()
    with contextlib.suppress(redis.RedisError):
        redis.Redis.from_url(s.redis_url, socket_timeout=2).set(
            BUSY_KEY,
            json.dumps(
                {
                    "task": "analyst run",
                    "run_id": str(run_id),
                    "stage": stage,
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
    """One full run through the LangGraph workflow (app/agents/graph.py)."""
    from app.agents import graph

    ctx = graph.Ctx(db, symbol, trigger, router, judge_client, with_judge)
    try:
        final = graph.run(ctx)
    finally:
        idle()
    t = final.get("tally") or {}
    return {
        "run_id": final["run_id"],
        "status": ctx.run.status,
        "detail": ctx.run.error,
        "tally": t.get("counts"),
        "debate": ctx.run.debate or None,
        "minutes": round((time.monotonic() - ctx.t0) / 60, 1),
        "judge": final.get("judge"),
        "consensus": final.get("consensus"),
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
    reps = db.scalars(
        select(AnalystReportRow)
        .where(AnalystReportRow.run_id == run_row.id)
        .order_by(AnalystReportRow.created_at)
    ).all()
    msgs = db.scalars(
        select(DebateMessageRow).where(DebateMessageRow.run_id == run_row.id).order_by(DebateMessageRow.seq)
    ).all()
    cons = db.scalars(select(ConsensusReportRow).where(ConsensusReportRow.run_id == run_row.id)).first()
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
        "reports": sorted(
            (serialize_report(r) for r in reps if r.stage == "original"),
            key=lambda r: order.get(r["role"], 99),
        ),
        "revised": sorted(
            (serialize_report(r) for r in reps if r.stage == "revised"),
            key=lambda r: order.get(r["role"], 99),
        ),
        "debate": run_row.debate or {},
        "debate_messages": [serialize_message(m) for m in msgs],
        "consensus": serialize_consensus(db, cons) if cons else None,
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


def serialize_message(m: DebateMessageRow) -> dict:
    return {
        "seq": m.seq,
        "round": m.round,
        "speaker_role": m.speaker_role,
        "target_role": m.target_role,
        "stance": m.stance,
        "claim": m.claim,
        "evidence_ids": m.evidence_ids,
        "served_model": m.served_model,
        "created_at": m.created_at.isoformat(),
    }


def serialize_consensus(db: Session, c: ConsensusReportRow, with_inputs: bool = False) -> dict:
    votes = db.scalars(select(VoteRow).where(VoteRow.consensus_id == c.id).order_by(VoteRow.role)).all()
    out = {
        "id": str(c.id),
        "run_id": str(c.run_id),
        "instrument": c.instrument,
        "created_at": c.created_at.isoformat(),
        "decision": c.decision,
        "pre_veto_decision": c.pre_veto_decision,
        "vote_decision": c.vote_decision,
        "judge_direction": c.judge_direction,
        "judge_confidence": c.judge_confidence,
        "bullish_pct": c.bullish_pct,
        "bearish_pct": c.bearish_pct,
        "neutral_pct": c.neutral_pct,
        "voters": c.voters,
        "withdrawn": c.withdrawn,
        "weighted_score": c.weighted_score,
        "weighted_confidence": c.weighted_confidence,
        "disagreement": c.disagreement,
        "risk_status": c.risk_status,
        "approved": c.approved,
        "veto_reasons": c.veto_reasons,
        "no_trade_reasons": c.no_trade_reasons,
        "trade_plan": c.trade_plan,
        "reasoning": c.reasoning,
        "config": c.inputs.get("config"),
        "context": c.inputs.get("context"),
        "votes": [
            {
                "role": v.role,
                "report_id": str(v.report_id) if v.report_id else None,
                "stage": v.stage,
                "original_direction": v.original_direction,
                "direction": v.direction,
                "confidence": v.confidence,
                "components": v.components,
                "weight": v.weight,
            }
            for v in votes
        ],
    }
    if with_inputs:
        out["inputs"] = c.inputs
    return out


STORED_FIELDS = (
    "decision",
    "pre_veto_decision",
    "vote_decision",
    "judge_direction",
    "judge_confidence",
    "risk_status",
    "approved",
    "veto_reasons",
    "no_trade_reasons",
    "trade_plan",
    "reasoning",
)


def verify_consensus(db: Session, c: ConsensusReportRow) -> dict:
    """Recompute the decision from the stored inputs and compare it with what was stored."""
    from app.consensus import decision

    out = decision.compute(c.inputs)
    agg = out["aggregate"]
    stored = {k: getattr(c, k) for k in STORED_FIELDS} | {
        "bullish_pct": c.bullish_pct,
        "bearish_pct": c.bearish_pct,
        "neutral_pct": c.neutral_pct,
        "weighted_score": c.weighted_score,
        "disagreement": c.disagreement,
        "voters": c.voters,
    }
    fresh = {k: out[k] for k in STORED_FIELDS} | {
        "bullish_pct": agg["bullish_pct"],
        "bearish_pct": agg["bearish_pct"],
        "neutral_pct": agg["neutral_pct"],
        "weighted_score": agg["score"],
        "disagreement": agg["disagreement"],
        "voters": agg["voters"],
    }
    stored_votes = {
        v.role: (v.direction, v.weight)
        for v in db.scalars(select(VoteRow).where(VoteRow.consensus_id == c.id))
    }
    fresh_votes = {v["role"]: (v["direction"], v["weight"]) for v in out["votes"]}
    diffs = [k for k in stored if stored[k] != fresh[k]]
    if stored_votes != fresh_votes:
        diffs.append("votes")
    return {"consensus_id": str(c.id), "reproducible": not diffs, "differences": diffs, "recomputed": fresh}


def latest_run(db: Session, symbol: str) -> AnalysisRunRow | None:
    return db.scalars(
        select(AnalysisRunRow)
        .where(AnalysisRunRow.instrument == symbol)
        .order_by(AnalysisRunRow.started_at.desc())
        .limit(1)
    ).first()
