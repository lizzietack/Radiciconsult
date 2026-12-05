"""Phase 4 workflow (LangGraph) against the real Postgres, with SIMULATED model replies.

Shows the debate, reassessment, weighted vote, Claude's verdict, no-trade gates and risk veto working
together and being stored append-only and reproducibly. It is NOT evidence that real models debate well;
the live test (tests/live/test_live_ollama.py) runs the same workflow on real models.
"""

import json
from datetime import timedelta

import anthropic
import httpx
import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.agents import graph, monitor, team
from app.core.config import get_settings
from app.llm.providers import LLMError
from app.models import (
    AnalystReportRow,
    ConsensusReportRow,
    DebateMessageRow,
    ModelUsageRow,
    NewsItemRow,
    VoteRow,
)
from tests.integration import test_team as tt
from tests.integration.test_judge import GOOD, FakeClient, fake_redis  # noqa: F401
from tests.integration.test_market_data import _seed_fresh, db, now, oanda_primary  # noqa: F401
from tests.integration.test_team import SYM, fake_chat, router, seed

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def cfg(monkeypatch):
    s = get_settings()
    for k, v in (
        ("analyst_model", "local-default"),
        ("strategist_model", "local-default"),
        ("role_models", {}),
        ("llm_fallback_models", []),
        ("cloud_llm_enabled", False),
        ("debate_enabled", True),
        ("debate_max_rounds", 2),
        ("debate_token_budget", 80_000),
        ("risk_min_data_quality", "warning"),  # the synthetic seed has no news, which is a warning
        ("risk_min_rr", 0.0),
        ("risk_officer_can_veto", True),
    ):
        monkeypatch.setattr(s, k, v)
    for d in (tt.DEBATE, tt.REASSESS, tt.RISK_RATING):
        d.clear()
    yield
    for d in (tt.DEBATE, tt.REASSESS, tt.RISK_RATING):
        d.clear()


def rows(db, model, run_id, *order):  # noqa: F811
    q = select(model).where(model.run_id == run_id)
    return db.scalars(q.order_by(*order) if order else q).all()


def consensus(db, run_id) -> ConsensusReportRow:  # noqa: F811
    return db.scalars(select(ConsensusReportRow).where(ConsensusReportRow.run_id == run_id)).one()


def test_split_team_debates_reassesses_votes_and_decides(db, fake_redis):  # noqa: F811
    seed(db)
    prompts: list = []
    judge_client = FakeClient(json.dumps(GOOD))
    out = team.run(db, SYM, router=router(db, fake_chat(prompts)), judge_client=judge_client)
    rid = out["run_id"]

    # debate: round 1 = the two sides of the split plus the Risk Officer; round 2 = those challenged
    d = out["debate"]
    assert d["held"] and d["rounds"] == 2 and d["stopped_because"] == "no open challenges"
    msgs = rows(db, DebateMessageRow, rid, DebateMessageRow.seq)
    r1 = [m for m in msgs if m.round == 1]
    assert {m.speaker_role for m in r1} == {"technical", "intermarket", "risk"}
    assert all(m.stance == "challenge" and m.evidence_ids for m in r1)
    assert {m.speaker_role for m in msgs if m.round == 2} == {"technical", "intermarket"}
    assert all(m.stance == "concession" for m in msgs if m.round == 2)
    facts = {
        f["id"]
        for f in team.serialize_run(db, team.latest_run(db, SYM), with_evidence=True)["evidence"]["facts"]
    }
    assert all(set(m.evidence_ids) <= facts for m in msgs)
    # the debate prompt shows the disagreement and the earlier rounds; specialists stayed independent before it
    r2_prompt = next(p for p in prompts if "Round 2." in p["user"])
    assert "<debate_so_far>" in r2_prompt["user"] and "[round 1]" in r2_prompt["user"]

    # reassessment: only the specialists who took part; originals untouched, revisions are new rows
    reps = rows(db, AnalystReportRow, rid)
    revised = {r.role: r for r in reps if r.stage == "revised"}
    assert set(revised) == {"technical", "intermarket"}
    orig = {r.role: r for r in reps if r.stage == "original"}
    assert len(orig) == 9 and revised["technical"].extra["original_report_id"] == str(orig["technical"].id)
    assert revised["technical"].extra["decision"] == "maintain"

    # votes: 7 specialists, every component stored; revised reports used where they exist
    votes = {v.role: v for v in rows(db, VoteRow, rid)}
    assert len(votes) == 7 and votes["technical"].stage == "revised" and votes["news"].stage == "original"
    assert {"accuracy", "calibration", "evidence", "freshness", "timeframe"} <= set(votes["quant"].components)
    assert votes["quant"].components["outcomes_recorded"] == 0

    # Claude saw the debate and the vote; the decision is stored and reproducible
    prompt = judge_client.calls[0]["messages"][0]["content"]
    assert '<debate rounds="2">' in prompt and "<weighted_vote" in prompt and '"stage": "revised"' in prompt
    c = consensus(db, rid)
    assert c.judge_direction == "BULLISH" and c.voters == 7
    assert c.decision in ("BUY", "NO_TRADE") and c.inputs["ballots"]
    assert c.decision == "BUY" or c.veto_reasons or c.no_trade_reasons
    check = team.verify_consensus(db, c)
    assert check["reproducible"], check["differences"]

    # usage is labelled by stage
    labels = set(db.scalars(select(ModelUsageRow.role).where(ModelUsageRow.run_id == rid)))
    assert {"technical:debate", "risk:debate", "technical:reassess"} <= labels

    view = team.serialize_run(db, team.latest_run(db, SYM))
    assert len(view["debate_messages"]) == len(msgs) and len(view["revised"]) == 2
    assert view["consensus"]["id"] == str(c.id) and len(view["consensus"]["votes"]) == 7

    # monitoring (Phase 5): the run's decision, positions before/after, debate, usage, all from stored rows
    m = monitor.monitor(db, SYM)
    row = next(x for x in m["runs"] if x["id"] == str(rid))
    assert row["decision"] == c.decision and row["judge_direction"] == "BULLISH"
    assert row["debate"] == {
        "held": True,
        "rounds": 2,
        "messages": len(msgs),
        "failed_turns": 0,
        "not_reassessed": 0,
    }
    tech = row["positions"]["technical"]
    assert tech["original"]["bias"] == orig["technical"].bias and tech["decision"] == "maintain"
    assert row["positions"]["news"]["final"] == row["positions"]["news"]["original"]
    n_calls = db.scalar(select(func.count()).select_from(ModelUsageRow).where(ModelUsageRow.run_id == rid))
    assert row["usage"]["calls"] == n_calls and row["fallbacks"] == [] and row["withdrawn"] == []
    assert m["today"]["runs"] >= 1 and m["schedule"]["interval_minutes"] >= 0


def test_revised_and_withdrawn_positions_drive_the_vote(db, fake_redis):  # noqa: F811
    seed(db)
    tt.REASSESS.update(
        {"Technical Analyst": ("revise", "neutral"), "Intermarket Analyst": ("withdraw", "neutral")}
    )
    out = team.run(db, SYM, router=router(db, fake_chat([])), judge_client=FakeClient(json.dumps(GOOD)))
    reps = rows(db, AnalystReportRow, out["run_id"])
    tech = [r for r in reps if r.role == "technical"]
    assert sorted((r.stage, r.bias) for r in tech) == [("original", "bullish"), ("revised", "neutral")]
    inter = next(r for r in reps if r.role == "intermarket" and r.stage == "revised")
    assert inter.status == "withdrawn" and inter.extra["decision"] == "withdraw"
    votes = {v.role: v for v in rows(db, VoteRow, out["run_id"])}
    assert (votes["technical"].original_direction, votes["technical"].direction) == ("bullish", "neutral")
    assert votes["intermarket"].direction == "withdrawn" and votes["intermarket"].weight == 0
    assert votes["intermarket"].components["excluded"] == "withdrew after the debate"
    c = consensus(db, out["run_id"])
    assert c.voters == 6 and c.withdrawn == 1 and c.neutral_pct == 100


def test_no_disagreement_means_no_debate(db, fake_redis):  # noqa: F811
    seed(db)
    prompts: list = []
    base = fake_chat(prompts)

    def agreeing(spec, system, messages, schema, max_tokens):
        res = base(spec, system, messages, schema, max_tokens)
        body = json.loads(res.text)
        if "consensus_strength" in body:
            res.text = json.dumps(body | {"disagreements": [], "consensus_strength": "moderate"})
        elif "bias" in body:
            res.text = json.dumps(body | {"bias": "neutral"})
        return res

    out = team.run(db, SYM, router=router(db, agreeing), with_judge=False)
    assert not out["debate"]["held"] and "no disagreement" in out["debate"]["reason"]
    assert rows(db, DebateMessageRow, out["run_id"]) == []
    assert not any("Round 1." in p["user"] for p in prompts)
    c = consensus(db, out["run_id"])
    assert c.decision == "NEUTRAL_WAIT" and c.judge_direction is None
    assert "unavailable" in c.reasoning[0]


def test_debate_stops_at_max_rounds_and_token_budget(db, fake_redis, monkeypatch):  # noqa: F811
    seed(db)
    tt.DEBATE.update({"Technical Analyst": "challenge", "Intermarket Analyst": "challenge"})
    out = team.run(db, SYM, router=router(db, fake_chat([])), with_judge=False)
    assert out["debate"]["rounds"] == 2 and out["debate"]["stopped_because"] == "maximum of 2 rounds"

    monkeypatch.setattr(get_settings(), "debate_token_budget", 1000)  # one simulated turn costs 900
    out = team.run(db, SYM, router=router(db, fake_chat([])), with_judge=False)
    d = out["debate"]
    assert d["stopped_because"] == "token budget of 1000 reached" and len(d["turns"]) == 2
    # The reassessment is not cut by the debate's budget: everyone who took part still reassesses.
    assert d["reassessment"] and all(r["ok"] for r in d["reassessment"])
    revised = [r for r in rows(db, AnalystReportRow, out["run_id"]) if r.stage == "revised"]
    assert len(revised) == len(d["reassessment"])


def test_risk_veto_is_enforced(db, fake_redis, monkeypatch):  # noqa: F811
    seed(db)
    monkeypatch.setattr(get_settings(), "risk_min_rr", 100.0)  # no real setup reaches 100:1
    out = team.run(db, SYM, router=router(db, fake_chat([])), judge_client=FakeClient(json.dumps(GOOD)))
    c = consensus(db, out["run_id"])
    assert c.pre_veto_decision == "BUY" and c.decision == "NO_TRADE"
    assert c.risk_status == "vetoed" and not c.approved
    # the synthetic series may have no resistance above the price; either way the long is refused
    assert "below the minimum 100.0" in c.veto_reasons[0] or "cannot be measured" in c.veto_reasons[0]
    assert c.trade_plan["side"] == "long"

    # the database itself refuses a vetoed proposal marked approved, or an approval without a plan
    for bad in (
        {"veto_reasons": ["rr too low"], "decision": "BUY", "approved": True, "risk_status": "approved"},
        {"veto_reasons": ["rr too low"], "decision": "BUY", "approved": False, "risk_status": "vetoed"},
        {
            "veto_reasons": [],
            "decision": "BUY",
            "approved": True,
            "risk_status": "approved",
            "trade_plan": None,
        },
        {"veto_reasons": [], "decision": "NEUTRAL_WAIT", "approved": True, "risk_status": "approved"},
    ):
        row = ConsensusReportRow(
            run_id=c.run_id,
            instrument=SYM,
            pre_veto_decision="BUY",
            no_trade_reasons=[],
            trade_plan={"side": "long"},
            inputs={},
        )
        for k, v in bad.items():
            setattr(row, k, v)
        with pytest.raises(IntegrityError), db.begin_nested():
            db.add(row)
            db.flush()


def test_approved_when_risk_rules_pass(db, fake_redis, monkeypatch):  # noqa: F811
    seed(db)
    real_build = graph.evidence.build

    def build(db, snap):
        # Give the long side a 2:1 setup and keep volatility normal, so every risk rule passes.
        cat = real_build(db, snap)
        r = cat.computed["risk"]
        r["long"] = r["long"] | {"target": r["price"] + 2 * r["stop_distance"], "rr": 2.0}
        r["atr_percentile_h4"] = 50.0
        return cat

    monkeypatch.setattr(graph.evidence, "build", build)
    out = team.run(db, SYM, router=router(db, fake_chat([])), judge_client=FakeClient(json.dumps(GOOD)))
    c = consensus(db, out["run_id"])
    assert (c.decision, c.risk_status, c.approved) == ("BUY", "approved", True), c.reasoning
    assert c.trade_plan["stop"] < c.trade_plan["entry"] < c.trade_plan["target"]
    assert c.trade_plan["invalidation"] == GOOD["invalidation"]


def test_risk_officer_unacceptable_vetoes(db, fake_redis):  # noqa: F811
    seed(db)
    tt.RISK_RATING["value"] = "unacceptable"
    out = team.run(db, SYM, router=router(db, fake_chat([])), judge_client=FakeClient(json.dumps(GOOD)))
    c = consensus(db, out["run_id"])
    assert c.decision == "NO_TRADE" and "the Risk Officer rated the risk unacceptable" in c.veto_reasons


def test_critical_news_during_analysis_forces_no_trade(db, fake_redis):  # noqa: F811
    seed(db)
    base = fake_chat([])
    sent = []

    def chat(spec, system, messages, schema, max_tokens):
        if not sent:  # the story breaks while the first analyst is working
            db.add(
                NewsItemRow(
                    provider="finnhub",
                    source="Reuters",
                    url="https://example.com/fed",
                    title="Fed announces emergency rate cut",
                    published_at=now(),
                    retrieved_at=now() + timedelta(minutes=1),
                    topics=["fed", "gold"],
                    relevance=5,
                    content_hash="emergency-cut",
                    validation_status="valid",
                )
            )
            db.flush()
            sent.append(1)
        return base(spec, system, messages, schema, max_tokens)

    out = team.run(db, SYM, router=router(db, chat), judge_client=FakeClient(json.dumps(GOOD)))
    c = consensus(db, out["run_id"])
    assert c.decision == "NO_TRADE" and not c.approved
    assert any("Fed announces emergency rate cut" in r for r in c.no_trade_reasons)


def test_data_stale_at_decision_forces_no_trade(db, fake_redis, monkeypatch):  # noqa: F811
    seed(db)
    base = fake_chat([])

    def chat(spec, system, messages, schema, max_tokens):
        # the quote feed stops while the team works: by decision time the quote is too old
        monkeypatch.setattr(graph.snapshot, "quote_max_age", lambda *a: timedelta(seconds=-1))
        return base(spec, system, messages, schema, max_tokens)

    out = team.run(db, SYM, router=router(db, chat), judge_client=FakeClient(json.dumps(GOOD)))
    c = consensus(db, out["run_id"])
    assert c.decision == "NO_TRADE" and any("became stale" in r for r in c.no_trade_reasons)


def test_cloud_connectivity_lost_mid_run(db, fake_redis):  # noqa: F811
    """Analysts answer, then every model call fails from the debate on, and Claude is unreachable."""
    seed(db)
    base = fake_chat([])

    def chat(spec, system, messages, schema, max_tokens):
        if "debate between" in system or "decision" in schema["properties"]:
            raise LLMError("unavailable", "network unreachable")
        return base(spec, system, messages, schema, max_tokens)

    down = anthropic.APIConnectionError(request=httpx.Request("POST", "https://api.anthropic.com"))
    out = team.run(db, SYM, router=router(db, chat), judge_client=FakeClient(raises=down))
    d = out["debate"]
    assert d["held"] and d["stopped_because"] == "no messages in the round"
    assert all(not t["ok"] and "network unreachable" in t["error"] for t in d["turns"])
    assert rows(db, DebateMessageRow, out["run_id"]) == []
    c = consensus(db, out["run_id"])
    assert c.judge_direction is None and "could not reach the Anthropic API" in c.reasoning[0]
    assert all(v.stage == "original" for v in rows(db, VoteRow, out["run_id"]))
    assert team.verify_consensus(db, c)["reproducible"]


def test_rejected_snapshot_records_no_trade_consensus(db, fake_redis):  # noqa: F811
    _seed_fresh(db, stale_by=timedelta(hours=6))
    calls: list = []
    out = team.run(db, SYM, router=router(db, fake_chat(calls)), judge_client=FakeClient(json.dumps(GOOD)))
    assert out["status"] == "aborted" and calls == []
    c = consensus(db, out["run_id"])
    assert c.decision == "NO_TRADE" and c.voters == 0 and "rejected" in " ".join(c.no_trade_reasons)
    assert team.verify_consensus(db, c)["reproducible"]


def test_debate_votes_and_consensus_are_append_only(db, fake_redis):  # noqa: F811
    seed(db)
    out = team.run(db, SYM, router=router(db, fake_chat([])), with_judge=False)
    for table in ("debate_messages", "votes", "consensus_reports"):
        with pytest.raises(DBAPIError, match="append-only"), db.begin_nested():
            db.execute(text(f"delete from {table} where run_id = :r"), {"r": out["run_id"]})
    assert db.scalar(select(func.count()).select_from(VoteRow).where(VoteRow.run_id == out["run_id"])) == 7


def test_tampered_inputs_are_detected(db, fake_redis):  # noqa: F811
    seed(db)
    out = team.run(db, SYM, router=router(db, fake_chat([])), judge_client=FakeClient(json.dumps(GOOD)))
    c = consensus(db, out["run_id"])
    db.expunge(c)
    c.inputs = c.inputs | {"judge": c.inputs["judge"] | {"direction": "BEARISH"}}
    assert not team.verify_consensus(db, c)["reproducible"]
