"""A full analyst-team run against the real Postgres, with SIMULATED model replies.

Shows that the pipeline stores nine structured reports, keeps specialists independent, records model
usage, degrades safely when the model is down, and hands the reports to the judge. It is NOT evidence
that a real model produces valid reports: tests/live/test_live_ollama.py checks that on a machine with
Ollama and a model installed.
"""

import json
import math
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

from app.agents import strategist, team
from app.agents.roles import ALL_ROLES
from app.core.config import get_settings
from app.data import ingest
from app.data.types import Candle, Quote
from app.llm.providers import ChatResult, LLMError
from app.llm.registry import ModelSpec
from app.llm.router import Router
from app.models import AnalysisRunRow, AnalystReportRow, JudgeVerdictRow, MacroObservationRow, ModelUsageRow
from tests.integration.test_judge import GOOD, FakeClient, fake_redis  # noqa: F401
from tests.integration.test_market_data import _seed_fresh, db, now, oanda_primary  # noqa: F401

pytestmark = pytest.mark.integration
SYM = "BTCUSD"
LOCAL = ModelSpec("local-default", "ollama", "sim-model", local=True, approved=True)
TF_MIN = {"M5": 5, "M15": 15, "M30": 30, "H1": 60, "H4": 240, "D1": 1440}
BIAS = {"Technical Analyst": "bullish", "Intermarket Analyst": "bearish"}
DEBATE: dict = {}  # title -> stance forced in every round
REASSESS: dict = {}  # title -> (decision, bias) after the debate
RISK_RATING: dict = {}


def price(i: int) -> float:
    return 100 + 5 * math.sin(i / 7) + 0.03 * i + 0.8 * math.sin(i * 1.3)


def _floor(t, sec):
    return datetime.fromtimestamp(int(t.timestamp()) // sec * sec, UTC)


def seed(db, n_daily=300):  # noqa: F811
    t = now()
    for tf, m in TF_MIN.items():
        base = _floor(t, m * 60)
        n = n_daily if tf == "D1" else 200
        bars = []
        for k in range(n):
            i = n - k
            ts = base - timedelta(minutes=m * k)
            o, c = price(i - 1), price(i)
            bars.append(
                Candle(
                    SYM,
                    tf,
                    ts,
                    D(f"{o:.4f}"),
                    D(f"{max(o, c) + 0.3:.4f}"),
                    D(f"{min(o, c) - 0.3:.4f}"),
                    D(f"{c:.4f}"),
                    None,
                    k > 0,
                    "oanda",
                    t,
                )
            )
        ingest.store_candles(db, bars, t)
    d0 = _floor(t, 86400)
    w0 = d0 - timedelta(days=d0.weekday())
    ingest.store_candles(
        db,
        [
            Candle(
                SYM,
                "W1",
                w0 - timedelta(weeks=k),
                D(100),
                D(106),
                D(95),
                D(f"{price(60 - k):.4f}"),
                None,
                k > 0,
                "oanda",
                t,
            )
            for k in range(60)
        ],
        t,
    )
    ingest.store_quotes(
        db,
        [Quote(SYM, t, D(f"{price(200):.4f}"), D(f"{price(200):.4f}"), True, "oanda", t, quote_type="last")],
        t,
    )
    for sid, lvl in (("DFII10", 2.0), ("DGS10", 4.2), ("DTWEXBGS", 120.0)):
        for k in range(120):
            d = (t - timedelta(days=k)).date()
            db.merge(
                MacroObservationRow(
                    series_id=sid,
                    obs_date=d,
                    provider="fred",
                    value=D(f"{lvl + 0.01 * math.sin(k):.4f}"),
                    retrieved_at=t,
                )
            )
    db.commit()


def fake_chat(prompts: list, fail: dict | None = None):
    """Valid replies built from each request's own schema (so ids are always real ones)."""
    fail = fail or {}

    def fn(spec, system, messages, schema, max_tokens):
        title = system.split("You are the ")[1].split(" in a research team")[0]
        prompts.append({"title": title, "system": system, "user": messages[0]["content"], "n": len(messages)})
        if title in fail and fail[title] > 0:
            fail[title] -= 1
            r = fail.get("_reply")
            if isinstance(r, Exception):
                raise r
            return ChatResult(r, spec.model, 10, 5, 7)
        props = schema["properties"]
        if "messages" in props:  # a debate turn
            item = props["messages"]["items"]["properties"]
            targets, ids = item["target_role"]["enum"], item["evidence_ids"]["items"]["enum"]
            me = next((r.key for r in ALL_ROLES if r.title == title), None)
            first = "Round 1." in messages[0]["content"]
            target = next(
                t for t in (("intermarket" if me == "technical" else "technical"), *targets) if t in targets
            )
            stance = DEBATE.get(title, "challenge" if first else "concession")
            body = {
                "messages": [
                    {
                        "target_role": target,
                        "stance": stance,
                        "claim": f"{title} argues",
                        "evidence_ids": ids[:1],
                    }
                ]
            }
            return ChatResult(json.dumps(body), "sim-model:7b", 800, 100, 900)
        if "consensus_strength" in props:
            ids = props["disagreements"]["items"]["properties"]["evidence_ids"]["items"]["enum"]
            body = {
                "summary": "Technical and intermarket analysts disagree.",
                "bias": "neutral",
                "confidence": 45,
                "consensus_strength": "split",
                "disagreements": [
                    {
                        "roles": ["technical", "intermarket"],
                        "topic": "dollar vs structure",
                        "evidence_ids": ids[:2],
                    }
                ],
                "challenges": [{"role": "sentiment", "issue": "thin evidence"}],
                "further_investigation": ["wait for CPI"],
            }
        else:
            ids = props["supporting_evidence"]["items"]["properties"]["evidence_id"]["enum"]
            bias = BIAS.get(title, "neutral")
            body = {
                "bias": bias,
                "confidence": 55,
                "timeframe": "H4",
                "horizon": "3d",
                "summary": f"{title} view",
                "supporting_evidence": [{"evidence_id": ids[0], "why": "because"}],
                "opposing_evidence": [{"evidence_id": ids[-1], "why": "however"}],
                "key_levels": [],
                "expected_conditions": "range",
                "invalidation": "a break of the range",
                "hypotheses": [],
            }
            if "assessment" in props:
                body["assessment"] = RISK_RATING.get("value", "caution")
            if "decision" in props:  # reassessment after the debate
                decision, new_bias = REASSESS.get(title, ("maintain", bias))
                body |= {"decision": decision, "bias": new_bias, "change_reason": f"{title}: {decision}"}
        return ChatResult(json.dumps(body), "sim-model:7b", 1000, 200, 1500)

    return fn


def router(db, chat):  # noqa: F811
    return Router(db, reg={"local-default": LOCAL}, chat_fn=chat, lock_factory=None)


@pytest.fixture(autouse=True)
def cfg(monkeypatch):
    s = get_settings()
    for k, v in (
        ("analyst_model", "local-default"),
        ("strategist_model", "local-default"),
        ("role_models", {}),
        ("llm_fallback_models", []),
        ("cloud_llm_enabled", False),
        ("debate_enabled", False),  # Phase 3 behaviour; the debate is tested in test_workflow.py
    ):
        monkeypatch.setattr(s, k, v)


def test_full_run_stores_nine_reports_and_judge_sees_them(db, fake_redis):  # noqa: F811
    seed(db)
    prompts: list = []
    judge_client = FakeClient(json.dumps(GOOD))
    out = team.run(db, SYM, router=router(db, fake_chat(prompts)), judge_client=judge_client)
    assert out["status"] == "completed", out
    assert out["tally"] == {"bullish": 1, "bearish": 1, "neutral": 5, "withdrawn": 0}
    run = db.get(AnalysisRunRow, out["run_id"])
    reps = db.scalars(select(AnalystReportRow).where(AnalystReportRow.run_id == run.id)).all()
    assert sorted(r.role for r in reps) == sorted(r.key for r in ALL_ROLES)
    assert all(r.status == "ok" for r in reps)

    # evidence: real computed facts, estimates flagged, risk numbers deterministic
    facts = {f["id"]: f for f in run.evidence["facts"]}
    assert {"tech:H4:rsi14", "tech:D1:ema50", "quant:vol20d", "macro:DFII10", "risk:rr_long"} <= set(facts)
    assert all(f["is_estimate"] for i, f in facts.items() if i.startswith("liq:"))
    assert "inter:corr_DFII10" in facts
    assert run.risk["stop_distance"] > 0 and run.risk["risk_status"] in (
        "within_limits",
        "veto_conditions_present",
    )
    assert any("volume" in g for g in run.evidence["gaps"]["liquidity"])

    # independence: specialists never see another report; the Risk Officer and Strategist do
    spec_prompts = [
        p for p in prompts if p["title"] not in ("Risk Management Officer", "Chief Market Strategist")
    ]
    assert len(spec_prompts) == 7
    assert not any("view" in p["user"] or "<specialist_reports>" in p["user"] for p in spec_prompts)
    risk_p = next(p for p in prompts if p["title"] == "Risk Management Officer")
    assert "<specialist_reports>" in risk_p["user"] and "Technical Analyst view" in risk_p["user"]
    strat = next(r for r in reps if r.role == "strategist")
    assert strat.extra["consensus_strength"] == "split" and strat.extra["tally"]["split"]

    # stored statements come from the catalogue
    tech = next(r for r in reps if r.role == "technical")
    sup = tech.supporting_evidence[0]
    assert sup["statement"] == facts[sup["evidence_id"]]["statement"]

    # usage: one row per call (9) plus the judge
    usage = db.scalars(select(ModelUsageRow).where(ModelUsageRow.run_id == run.id)).all()
    assert len([u for u in usage if u.role != "judge"]) == 9 and all(u.outcome == "ok" for u in usage)
    assert any(u.role == "judge" and float(u.est_cost_usd) > 0 for u in usage)

    # the judge got the reports, and its verdict is linked to the run
    (call,) = judge_client.calls
    prompt = call["messages"][0]["content"]
    assert "Team run status: completed" in prompt and '"role": "risk"' in prompt and "risk_engine" in prompt
    v = db.get(JudgeVerdictRow, run.judge_verdict_id)
    assert v.run_id == run.id and v.direction == "BULLISH"

    view = team.serialize_run(db, run)
    assert [r["role"] for r in view["reports"]] == [r.key for r in ALL_ROLES]
    assert view["usage"]["calls"] == 10 and view["judge_verdict"]["direction"] == "BULLISH"


def test_reports_are_append_only(db, fake_redis):  # noqa: F811
    seed(db)
    out = team.run(db, SYM, router=router(db, fake_chat([])), with_judge=False)
    rid = db.scalars(select(AnalystReportRow.id).where(AnalystReportRow.run_id == out["run_id"])).first()
    with pytest.raises(DBAPIError, match="append-only"):
        db.execute(text("update analyst_reports set bias='bearish' where id=:i"), {"i": rid})
        db.flush()


def test_invalid_reply_repaired_once(db):  # noqa: F811
    seed(db)
    prompts: list = []
    chat = fake_chat(prompts, {"Technical Analyst": 1, "_reply": '{"bias": "up"}'})
    out = team.run(db, SYM, router=router(db, chat), with_judge=False)
    assert out["status"] == "completed"
    tech = [p for p in prompts if p["title"] == "Technical Analyst"]
    assert len(tech) == 2 and tech[1]["n"] == 3  # original + assistant reply + correction request
    outcomes = db.scalars(
        select(ModelUsageRow.outcome).where(
            ModelUsageRow.run_id == out["run_id"], ModelUsageRow.role == "technical"
        )
    ).all()
    assert sorted(outcomes) == ["invalid_output", "ok"]


def test_model_down_withdraws_everyone_and_judge_still_rules(db, fake_redis):  # noqa: F811
    seed(db)

    def down(spec, system, messages, schema, max_tokens):
        raise LLMError("unavailable", "connection refused")

    judge_client = FakeClient(json.dumps(GOOD | {"direction": "NO_TRADE", "confidence": 50}))
    out = team.run(db, SYM, router=router(db, down), judge_client=judge_client)
    assert out["status"] == "failed" and out["tally"]["withdrawn"] == 7
    reps = db.scalars(select(AnalystReportRow).where(AnalystReportRow.run_id == out["run_id"])).all()
    assert len(reps) == 9 and all(r.bias == "withdrawn" for r in reps)
    assert "connection refused" in next(r for r in reps if r.role == "technical").error
    assert "no analyst produced a valid report" in next(r for r in reps if r.role == "strategist").error
    prompt = judge_client.calls[0]["messages"][0]["content"]
    assert "Team run status: failed" in prompt and '"status": "withdrawn"' in prompt


def test_rejected_snapshot_aborts_without_model_calls(db, fake_redis):  # noqa: F811
    _seed_fresh(db, stale_by=timedelta(hours=6))
    calls: list = []
    out = team.run(db, SYM, router=router(db, fake_chat(calls)), judge_client=FakeClient(json.dumps(GOOD)))
    assert out["status"] == "aborted" and calls == []
    assert out["judge"]["status"] == "skipped" and out["judge"]["direction"] == "NO_TRADE"
    assert (
        db.scalar(
            select(func.count()).select_from(AnalystReportRow).where(AnalystReportRow.run_id == out["run_id"])
        )
        == 0
    )


def test_time_budget_withdraws_remaining_roles(db, monkeypatch):  # noqa: F811
    seed(db)
    monkeypatch.setattr(get_settings(), "analysis_max_minutes", 0)
    calls: list = []
    out = team.run(db, SYM, router=router(db, fake_chat(calls)), with_judge=False)
    reps = db.scalars(select(AnalystReportRow).where(AnalystReportRow.run_id == out["run_id"])).all()
    assert out["status"] == "failed" and len(reps) == 9 and calls == []
    assert all(r.error == "time_budget_exhausted" for r in reps)


def test_strategist_tally_ignores_risk_officer():
    t = strategist.tally(
        [
            {"role": "risk", "bias": "neutral", "status": "ok"},
            {"role": "technical", "bias": "bullish", "status": "ok"},
        ]
    )
    assert t["counts"]["neutral"] == 0 and t["agreement"] == 1.0
