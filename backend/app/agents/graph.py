"""The analysis workflow as a LangGraph state machine (spec section 5).

    prepare ──(snapshot rejected)──► abort ──────────────────────────────► END
       │
    analyse (7 independent specialists) → risk_officer → strategist
       │
       ├─(disagreement)─► debate ──(more challenges, rounds and budget left)──► debate
       │                    │
       │                 reassess (maintain | revise | withdraw; originals kept)
       │                    │
       └─(no disagreement)──┴──► vote (deterministic) → judge (Claude) → decide (gates + risk veto) → END

Each node stores what it produced before the next one starts, so an interrupted run leaves an auditable
trail. Nodes share one context (database session, router, judge client); the graph state holds only
plain data.
"""

import json
import logging
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, TypedDict

from langgraph.graph import END, StateGraph
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents import analyst, debate, judge, strategist
from app.agents.roles import RISK_OFFICER, SPECIALISTS
from app.analysis import evidence
from app.consensus import decision
from app.core.config import get_settings
from app.data import queries, snapshot
from app.llm.router import Router, assigned_model
from app.models import (
    AnalysisRunRow,
    ConsensusReportRow,
    DebateMessageRow,
    EconomicEventRow,
    JudgeVerdictRow,
    MarketSnapshotRow,
    NewsItemRow,
    VoteRow,
)
from app.predictions import service as predictions

log = logging.getLogger(__name__)


class State(TypedDict, total=False):
    run_id: str
    aborted: bool
    reports: list[dict]  # original reports, serialized, in run order
    tally: dict
    speakers: list[str]  # who speaks in the next debate round
    round: int  # last debate round held
    messages: list[dict]  # the debate, in order
    debate_log: dict
    revised: dict  # role -> serialized revised report
    ballots: list[dict]
    vote: dict
    judge: dict | None
    consensus: dict


@dataclass
class Ctx:
    db: Session
    symbol: str
    trigger: str
    router: Router | None
    judge_client: Any
    with_judge: bool
    t0: float = field(default_factory=time.monotonic)
    snap: MarketSnapshotRow | None = None
    run: AnalysisRunRow | None = None
    cat: evidence.Catalogue | None = None
    debate_tokens0: int = 0

    def out_of_time(self) -> bool:
        return time.monotonic() - self.t0 > get_settings().analysis_max_minutes * 60


# ---------- helpers ----------


def _input_of(fid: str) -> str | None:
    """The snapshot input a fact was computed from (for the freshness weight)."""
    p = fid.split(":")
    if p[0] in ("tech", "liq", "quant") and len(p) > 2 and p[1] in ("M15", "H1", "H4", "D1", "W1"):
        return f"candles_{p[1]}"
    return {
        "price": "quote",
        "macro": "macro",
        "inter": "macro",
        "news": "news",
        "sent": "news",
        "quant": "candles_D1",
    }.get(p[0])


def _ballot(
    role: str, original: dict | None, revised: dict | None, cat, flagged: set[str], record: dict | None = None
) -> dict:
    final = revised or original
    if final is None or final["status"] != "ok":
        note = (
            "withdrew after the debate"
            if revised and revised["status"] != "ok"
            else "no valid report"
            if original
            else "not run"
        )
        return {
            "role": role,
            "report_id": final["id"] if final else None,
            "stage": final["stage"] if final else "original",
            "original_direction": original["bias"] if original else "withdrawn",
            "direction": "withdrawn",
            "confidence": None,
            "supporting": [],
            "opposing": [],
            "note": note,
        }
    sup = [c["evidence_id"] for c in final["supporting_evidence"]]
    opp = [c["evidence_id"] for c in final["opposing_evidence"]]
    cited = set(sup) | set(opp)
    reliability, calibration = predictions.ballot_inputs(record)
    return {
        "role": role,
        "report_id": final["id"],
        "stage": final["stage"],
        "original_direction": original["bias"],
        "direction": final["bias"],
        "confidence": final["confidence"],
        "timeframe": final["timeframe"],
        "supporting": sup,
        "opposing": opp,
        "estimates": sorted(i for i in cited if i in cat.facts and cat.facts[i].is_estimate),
        "stale": sorted(i for i in cited if _input_of(i) in flagged),
        # The analyst's scored track record (neutral until it has enough scored views; see predictions).
        "reliability": reliability,
        "calibration": calibration,
    }


def _judge_input(db: Session, res: dict | None) -> dict | None:
    if res is None:
        return None
    out = {
        "status": res.get("status"),
        "direction": res.get("direction"),
        "confidence": res.get("confidence"),
        "detail": res.get("detail"),
    }
    if res.get("verdict_id"):
        row = db.get(JudgeVerdictRow, res["verdict_id"])
        v = (row.verdict or {}) if row else {}
        out |= {"invalidation": v.get("invalidation"), "horizon": v.get("horizon")}
    return out


def _context(ctx: Ctx, reports: list[dict]) -> dict:
    """Facts for the no-trade gates, read at decision time."""
    s, db, snap, run = get_settings(), ctx.db, ctx.snap, ctx.run
    critical = []
    since = run.started_at
    for n in db.scalars(
        select(NewsItemRow)
        .where(
            NewsItemRow.retrieved_at >= since,
            NewsItemRow.relevance >= s.critical_news_min_relevance,
            NewsItemRow.validation_status != "rejected",
        )
        .order_by(NewsItemRow.published_at)
        .limit(5)
    ):
        critical.append(f"{n.title} ({n.source}, {n.published_at.isoformat()[:16]} UTC)")
    for e in db.scalars(
        select(EconomicEventRow).where(
            EconomicEventRow.importance == "high",
            EconomicEventRow.scheduled_at >= since,
            EconomicEventRow.scheduled_at <= datetime.now(UTC),
        )
    ):
        critical.append(
            f"high-impact release {e.event} ({e.country}) at {e.scheduled_at.isoformat()[:16]} UTC"
        )
    stale = None
    if snap.data_quality.get("market_open"):
        q = next((q for q in queries.latest_quotes(db) if q["instrument"] == snap.instrument), None)
        limit = snapshot.quote_max_age(snap.instrument).total_seconds()
        if q is None:
            stale = "no quote"
        elif q["age_seconds"] > limit:
            stale = f"latest quote is {q['age_seconds']:.0f} s old (limit {limit:.0f} s)"
    risk_rep = next((r for r in reports if r["role"] == "risk" and r["status"] == "ok"), None)
    return {
        "data_quality": snap.validation_status,
        "quality_ok": evidence.quality_ok(snap.validation_status),
        "data_issues": [*snap.data_quality.get("blocking", []), *snap.data_quality.get("warnings", [])],
        "critical_news": critical,
        "stale_at_decision": stale,
        "risk_officer_assessment": (risk_rep or {}).get("extra", {}).get("assessment"),
    }


def _persist_consensus(ctx: Ctx, inputs: dict) -> dict:
    out = decision.compute(inputs)
    agg = out["aggregate"]
    row = ConsensusReportRow(
        run_id=ctx.run.id,
        instrument=ctx.symbol,
        decision=out["decision"],
        pre_veto_decision=out["pre_veto_decision"],
        vote_decision=out["vote_decision"],
        judge_direction=out["judge_direction"],
        judge_confidence=out["judge_confidence"],
        bullish_pct=agg["bullish_pct"],
        bearish_pct=agg["bearish_pct"],
        neutral_pct=agg["neutral_pct"],
        voters=agg["voters"],
        withdrawn=agg["withdrawn"],
        weighted_score=agg["score"],
        weighted_confidence=agg["weighted_confidence"],
        disagreement=agg["disagreement"],
        risk_status=out["risk_status"],
        approved=out["approved"],
        veto_reasons=out["veto_reasons"],
        no_trade_reasons=out["no_trade_reasons"],
        trade_plan=out["trade_plan"],
        reasoning=out["reasoning"],
        inputs=inputs,
    )
    ctx.db.add(row)
    ctx.db.flush()
    for v in out["votes"]:
        ctx.db.add(
            VoteRow(
                run_id=ctx.run.id,
                consensus_id=row.id,
                role=v["role"],
                report_id=v["report_id"],
                stage=v["stage"],
                original_direction=v["original_direction"],
                direction=v["direction"],
                confidence=v["confidence"],
                components=v["components"],
                weight=v["weight"],
            )
        )
    ctx.db.commit()
    return {"id": str(row.id), "decision": row.decision, "approved": row.approved}


# ---------- nodes ----------


def build(ctx: Ctx):
    from app.agents import team  # helpers shared with the read side

    s = get_settings()
    db = ctx.db

    def prepare(state: State) -> State:
        ctx.snap = snapshot.build(db, ctx.symbol)
        cfg = {
            "models": {r.key: assigned_model(r.key) for r in (*SPECIALISTS, RISK_OFFICER)}
            | {"strategist": assigned_model("strategist")},
            "fallbacks": s.llm_fallback_models,
            "cloud_llm_enabled": s.cloud_llm_enabled,
            "debate": {
                "enabled": s.debate_enabled,
                "max_rounds": s.debate_max_rounds,
                "token_budget": s.debate_token_budget,
            },
            "consensus": decision.config_from_settings(),
        }
        ctx.run = AnalysisRunRow(
            instrument=ctx.symbol, snapshot_id=ctx.snap.id, status="running", trigger=ctx.trigger, config=cfg
        )
        db.add(ctx.run)
        db.commit()
        db.refresh(ctx.run)
        return {"run_id": str(ctx.run.id), "aborted": ctx.snap.validation_status == "rejected"}

    def abort(state: State) -> State:
        reason = ", ".join(ctx.snap.data_quality.get("blocking", []))
        run = ctx.run
        run.status, run.error, run.finished_at = "aborted", f"snapshot rejected: {reason}", datetime.now(UTC)
        db.commit()
        res = (
            judge.judge(db, ctx.symbol, snap=ctx.snap, run_id=run.id, client=ctx.judge_client).as_dict()
            if ctx.with_judge
            else None
        )
        if res and res.get("verdict_id"):
            run.judge_verdict_id = res["verdict_id"]
            db.commit()
        inputs = {
            "ballots": [],
            "config": decision.config_from_settings(),
            "judge": _judge_input(db, res),
            "risk": {},
            "context": {
                "data_quality": "rejected",
                "quality_ok": False,
                "critical_news": [],
                "stale_at_decision": f"snapshot rejected: {reason}",
            },
        }
        return {"judge": res, "consensus": _persist_consensus(ctx, inputs)}

    def analyse(state: State) -> State:
        ctx.cat = evidence.build(db, ctx.snap)
        ctx.run.evidence = {"facts": [f.as_dict() for f in ctx.cat.facts.values()], "gaps": ctx.cat.gaps}
        ctx.run.risk = ctx.cat.computed.get("risk", {})
        db.commit()
        ctx.router = ctx.router or Router(db, run_id=ctx.run.id)
        ctx.router.run_id = ctx.run.id
        reports = []
        for i, role in enumerate(SPECIALISTS, 1):
            team._progress(ctx.run.id, f"analysis {i}/7: {role.key}")
            rep = (
                team._out_of_time(role, s.analysis_max_minutes)
                if ctx.out_of_time()
                else analyst.analyse(role, ctx.cat, ctx.router)
            )
            reports.append(team._store(db, ctx.run, rep))
            log.info("analyst_report", extra={"role": role.key, "status": rep["status"], "bias": rep["bias"]})
        return {"reports": reports}

    def risk_officer(state: State) -> State:
        team._progress(ctx.run.id, "risk officer")
        reports = state["reports"]
        if ctx.out_of_time():
            rep = team._out_of_time(RISK_OFFICER, s.analysis_max_minutes)
        else:
            c = f"\n<specialist_reports>\n{analyst.peer_summary(reports)}\n</specialist_reports>\n"
            rep = analyst.analyse(RISK_OFFICER, ctx.cat, ctx.router, context=c)
        rep.setdefault("extra", {})["risk_engine"] = ctx.cat.computed.get("risk", {})
        return {"reports": [*reports, team._store(db, ctx.run, rep)]}

    def strategist_node(state: State) -> State:
        team._progress(ctx.run.id, "chief strategist")
        reports = state["reports"]
        if ctx.out_of_time():
            rep, t = (
                team._out_of_time(strategist.STRATEGIST, s.analysis_max_minutes),
                strategist.tally(reports),
            )
        else:
            rep, t = strategist.synthesise(reports, ctx.cat, ctx.router)
        reports = [*reports, team._store(db, ctx.run, rep)]
        ctx.run.tally = t
        ok = [r for r in reports if r["status"] == "ok"]
        db.commit()
        speakers, why = debate.first_speakers(reports, t)
        log_ = {"held": False, "reason": why, "rounds": 0, "turns": [], "stopped_because": None}
        if not s.debate_enabled:
            speakers, log_["reason"] = [], "debate disabled (DEBATE_ENABLED=false)"
        elif not ok:
            speakers, log_["reason"] = [], "no valid reports"
        elif speakers and ctx.out_of_time():
            speakers, log_["reason"] = [], "the run's time budget was used up before the debate"
        log_["held"] = bool(speakers)
        ctx.run.debate = log_
        db.commit()
        ctx.debate_tokens0 = ctx.router.tokens_used
        return {
            "reports": reports,
            "tally": t,
            "speakers": speakers,
            "round": 0,
            "messages": [],
            "debate_log": log_,
        }

    def debate_round(state: State) -> State:
        n = state["round"] + 1
        reports, msgs, log_ = state["reports"], list(state["messages"]), dict(state["debate_log"])
        new: list[dict] = []
        for sp in state["speakers"]:
            if ctx.router.tokens_used - ctx.debate_tokens0 >= s.debate_token_budget:
                log_["stopped_because"] = f"token budget of {s.debate_token_budget} reached"
                break
            if ctx.out_of_time():
                log_["stopped_because"] = "the run's time budget was used up"
                break
            team._progress(ctx.run.id, f"debate round {n}: {sp}")
            got, st = debate.speak(sp, n, reports, state["tally"], msgs + new, ctx.cat, ctx.router)
            log_["turns"] = [*log_["turns"], st]
            for m in got:
                seq = len(msgs) + len(new) + 1
                db.add(DebateMessageRow(run_id=ctx.run.id, seq=seq, **m))
                new.append(m | {"seq": seq})
            db.commit()
        ok = {r["role"] for r in reports if r["status"] == "ok"}
        nxt = debate.next_speakers(new, ok)
        log_["rounds"] = n
        log_["tokens"] = ctx.router.tokens_used - ctx.debate_tokens0
        if not log_["stopped_because"]:
            if not new:
                log_["stopped_because"] = "no messages in the round"
            elif not nxt:
                log_["stopped_because"] = "no open challenges"
            elif n >= s.debate_max_rounds:
                log_["stopped_because"] = f"maximum of {s.debate_max_rounds} rounds"
        ctx.run.debate = log_
        db.commit()
        return {
            "round": n,
            "messages": msgs + new,
            "speakers": [] if log_["stopped_because"] else nxt,
            "debate_log": log_,
        }

    def reassess(state: State) -> State:
        msgs, log_ = state["messages"], dict(state["debate_log"])
        by_role = {r["role"]: r for r in state["reports"]}
        involved = {m["speaker_role"] for m in msgs} | {m["target_role"] for m in msgs}
        revised, results = {}, []
        for role in SPECIALISTS:
            orig = by_role.get(role.key)
            if role.key not in involved or not orig or orig["status"] != "ok":
                continue
            # Not limited by the debate's token budget: every analyst who took part gets its say
            # (at most one call each), however much the debate itself used.
            if ctx.out_of_time():
                results.append(
                    {"role": role.key, "ok": False, "error": "time budget used up: original stands"}
                )
                continue
            team._progress(ctx.run.id, f"reassessment: {role.key}")
            fields, st = debate.reassess(role, orig, msgs, ctx.cat, ctx.router)
            results.append(st)
            if fields:
                revised[role.key] = team._store(db, ctx.run, fields)
        log_["reassessment"] = results
        log_["reassessment_tokens"] = ctx.router.tokens_used - ctx.debate_tokens0 - log_.get("tokens", 0)
        ctx.run.debate = log_
        db.commit()
        return {"revised": revised, "debate_log": log_}

    def vote(state: State) -> State:
        dq = ctx.snap.data_quality
        flagged = {
            w.split(":")[0] for w in dq.get("warnings", []) + dq.get("blocking", []) + dq.get("notes", [])
        }
        by_role = {r["role"]: r for r in state["reports"]}
        revised = state.get("revised") or {}
        records = predictions.track_record(db, ctx.snap.instrument)
        ballots = [
            _ballot(r.key, by_role.get(r.key), revised.get(r.key), ctx.cat, flagged, records.get(r.key))
            for r in SPECIALISTS
        ]
        from app.consensus import voting

        cfg = decision.config_from_settings()
        agg = voting.aggregate(voting.weigh(ballots, cfg), cfg)
        return {"ballots": ballots, "vote": agg}

    def judge_node(state: State) -> State:
        reports, revised = state["reports"], state.get("revised") or {}
        ok = [r for r in reports if r["status"] == "ok"]
        ctx.run.status = "completed" if len(ok) == len(reports) else "degraded" if ok else "failed"
        db.commit()
        if not ctx.with_judge:
            return {"judge": None}
        team._progress(ctx.run.id, "final judge (Claude)")
        risk = ctx.cat.computed.get("risk", {})
        view = team.judge_view(reports, risk) + [
            v
            | {
                "stage": "revised",
                "decision": r["extra"].get("decision"),
                "change_reason": r["extra"].get("change_reason"),
            }
            for r in revised.values()
            for v in team.judge_view([r], risk)
        ]
        extra = ""
        if state.get("messages"):
            extra += f'\n<debate rounds="{state["round"]}">\n{debate.transcript(state["messages"], ctx.cat)}\n</debate>'
        extra += f'\n<weighted_vote computed_by="code">{json.dumps(state["vote"])}</weighted_vote>'
        res = judge.judge(
            db,
            ctx.symbol,
            analyst_reports=view,
            snap=ctx.snap,
            run_id=ctx.run.id,
            client=ctx.judge_client,
            team_status=ctx.run.status,
            debate=extra,
        ).as_dict()
        if res.get("verdict_id"):
            ctx.run.judge_verdict_id = res["verdict_id"]
            db.commit()
        return {"judge": res}

    def decide(state: State) -> State:
        team._progress(ctx.run.id, "consensus and risk review")
        inputs = {
            "ballots": state["ballots"],
            "config": decision.config_from_settings(),
            "judge": _judge_input(db, state.get("judge")),
            "risk": ctx.cat.computed.get("risk", {}),
            "context": _context(ctx, state["reports"]),
        }
        c = _persist_consensus(ctx, inputs)
        ctx.run.finished_at = datetime.now(UTC)
        db.commit()
        return {"consensus": c}

    g = StateGraph(State)
    for name, fn in (
        ("prepare", prepare),
        ("abort", abort),
        ("analyse", analyse),
        ("risk_officer", risk_officer),
        ("strategist", strategist_node),
        ("debate", debate_round),
        ("reassess", reassess),
        ("vote", vote),
        ("judge", judge_node),
        ("decide", decide),
    ):
        g.add_node(name, fn)
    g.set_entry_point("prepare")
    g.add_conditional_edges(
        "prepare", lambda st: "abort" if st["aborted"] else "analyse", ["abort", "analyse"]
    )
    g.add_edge("abort", END)
    g.add_edge("analyse", "risk_officer")
    g.add_edge("risk_officer", "strategist")
    g.add_conditional_edges(
        "strategist", lambda st: "debate" if st["speakers"] else "vote", ["debate", "vote"]
    )
    g.add_conditional_edges(
        "debate", lambda st: "debate" if st["speakers"] else "reassess", ["debate", "reassess"]
    )
    g.add_edge("reassess", "vote")
    g.add_edge("vote", "judge")
    g.add_edge("judge", "decide")
    g.add_edge("decide", END)
    return g.compile()


def run(ctx: Ctx) -> dict:
    graph = build(ctx)
    return graph.invoke({}, {"recursion_limit": 25 + 2 * get_settings().debate_max_rounds})
