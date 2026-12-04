"""Consensus engine: weighted voting, the final decision and the risk veto. Pure functions, no database.

Covers the spec's scenarios at the decision level: all analysts bullish, all bearish, evenly divided,
Risk Officer veto, no valid opportunity, critical news during the analysis, stale data, a model
unavailable (withdrawn analysts, no judge), and reproducibility from stored inputs.
"""

import json

import pytest

from app.consensus import decision, voting

CFG = {
    "threshold": 0.25,
    "strong_threshold": 0.6,
    "strong_judge_confidence": 70,
    "max_disagreement": 0.75,
    "min_voters": 4,
    "evidence_target": 3.0,
    "weight_exponents": {"accuracy": 1, "calibration": 1, "evidence": 1, "freshness": 1, "timeframe": 1},
    "timeframe_relevance": {"H1": 0.6, "H4": 1.0, "D1": 1.0, "W1": 0.7},
    "min_rr": 1.5,
    "event_blackout_hours": 2.0,
    "extreme_vol_percentile": 95,
    "risk_officer_can_veto": True,
    "min_data_quality": "valid",
}
RISK = {
    "price": 3700.0,
    "stop_distance": 30.0,
    "long": {"stop": 3670.0, "target": 3760.0, "rr": 2.0},
    "short": {"stop": 3730.0, "target": 3655.0, "rr": 1.5},
    "risk_usd": 100.0,
    "position_oz": 3.33,
    "notional_usd": 12321.0,
    "hours_to_next_high_impact": 30.0,
    "atr_percentile_h4": 50.0,
}
CTX = {"data_quality": "valid", "quality_ok": True, "critical_news": [], "stale_at_decision": None}
ROLES = ["fundamental", "intermarket", "liquidity", "news", "quant", "sentiment", "technical"]


def ballot(role, direction, conf=60, sup=None, opp=("x:opp",), tf="H4", **kw):
    return {
        "role": role,
        "report_id": f"rep-{role}",
        "stage": "original",
        "original_direction": direction,
        "direction": direction,
        "confidence": conf,
        "timeframe": tf,
        "supporting": list(sup if sup is not None else (f"{role}:a", f"{role}:b", f"{role}:c")),
        "opposing": list(opp),
        "estimates": [],
        "stale": [],
        "reliability": {"hits": 0, "n": 0},
        "calibration": {"score": 1.0, "n": 0},
    } | kw


def team(dirs: dict, **kw) -> list[dict]:
    return [ballot(r, dirs.get(r, "neutral"), **kw) for r in ROLES]


def judged(direction, conf=65):
    return {"status": "ok", "direction": direction, "confidence": conf, "invalidation": "close below 3650"}


def run(ballots, judge=None, risk=RISK, ctx=CTX, cfg=CFG):
    return decision.compute({"ballots": ballots, "config": cfg, "judge": judge, "risk": risk, "context": ctx})


# ---------- voting maths ----------


def test_all_bullish_is_strong_buy_and_approved():
    out = run(team(dict.fromkeys(ROLES, "bullish"), conf=80), judged("BULLISH", 75))
    agg = out["aggregate"]
    assert agg["bullish_pct"] == 100 and agg["disagreement"] == 0 and agg["score"] == 0.8
    assert out["vote_decision"] == "STRONG_BUY" and out["decision"] == "STRONG_BUY"
    assert out["approved"] and out["risk_status"] == "approved"
    plan = out["trade_plan"]
    assert plan["side"] == "long" and plan["stop"] == 3670.0 and plan["reward_risk"] == 2.0
    assert plan["invalidation"] == "close below 3650"


def test_all_bearish_is_strong_sell():
    out = run(team(dict.fromkeys(ROLES, "bearish"), conf=80), judged("BEARISH", 75))
    assert out["aggregate"]["bearish_pct"] == 100 and out["decision"] == "STRONG_SELL"
    assert out["trade_plan"]["side"] == "short" and out["approved"]


def test_strong_needs_a_confident_judge():
    out = run(team(dict.fromkeys(ROLES, "bullish"), conf=80), judged("BULLISH", 60))
    assert out["decision"] == "BUY"


def test_evenly_divided_team_is_no_trade_on_disagreement():
    dirs = {
        "fundamental": "bullish",
        "intermarket": "bullish",
        "liquidity": "bullish",
        "news": "bearish",
        "quant": "bearish",
        "sentiment": "bearish",
        "technical": "neutral",
    }
    out = run(team(dirs), judged("BULLISH", 70))
    agg = out["aggregate"]
    assert agg["score"] == pytest.approx(0, abs=1e-9) and agg["disagreement"] > 0.75
    assert out["decision"] == "NO_TRADE" and not out["approved"]
    assert any("disagreement" in r for r in out["no_trade_reasons"])
    assert out["trade_plan"] is None and out["risk_status"] == "not_applicable"


def test_shared_evidence_counts_once():
    # Three analysts citing the same three facts are not three independent confirmations.
    shared = ["tech:H4:ema50", "tech:H4:rsi14", "tech:H4:structure"]
    copies = [ballot(r, "bullish", sup=shared) for r in ("liquidity", "quant", "technical")]
    independent = ballot("fundamental", "bullish")
    votes = {v["role"]: v for v in voting.weigh([*copies, independent], CFG)}
    assert votes["technical"]["components"]["independent_support"] == pytest.approx(1.0)
    assert votes["fundamental"]["components"]["independent_support"] == pytest.approx(3.0)
    assert votes["technical"]["weight"] < votes["fundamental"]["weight"]
    assert votes["technical"]["components"]["shared_facts"] == sorted(shared)


def test_estimates_stale_inputs_and_timeframe_reduce_weight():
    base = voting.weigh([ballot("a", "bullish")], CFG)[0]["weight"]
    est = voting.weigh([ballot("a", "bullish", estimates=["a:a", "a:b", "a:c"])], CFG)[0]["weight"]
    stale = voting.weigh([ballot("a", "bullish", stale=["a:a", "a:b", "a:c", "x:opp"])], CFG)[0]
    h1 = voting.weigh([ballot("a", "bullish", tf="H1")], CFG)[0]["weight"]
    assert est < base and stale["weight"] == pytest.approx(base * 0.5) and h1 == pytest.approx(base * 0.6)
    assert stale["components"]["stale_share"] == 1.0


def test_withdrawn_analysts_do_not_vote():
    bs = team(dict.fromkeys(ROLES, "bullish"))
    bs[0] |= {"direction": "withdrawn", "note": "withdrew after the debate"}
    votes = voting.weigh(bs, CFG)
    agg = voting.aggregate(votes, CFG)
    assert agg["voters"] == 6 and agg["withdrawn"] == 1
    w = next(v for v in votes if v["role"] == bs[0]["role"])
    assert w["weight"] == 0 and w["components"]["excluded"] == "withdrew after the debate"


def test_accuracy_prior_is_neutral_until_outcomes_exist():
    a, b = voting.weigh(
        [ballot("a", "bullish"), ballot("b", "bullish", reliability={"hits": 8, "n": 10})], CFG
    )
    assert a["components"]["accuracy"] == 0.5 and b["components"]["accuracy"] == pytest.approx(0.75)


# ---------- decision ----------


def test_judge_against_the_vote_is_no_trade():
    out = run(team(dict.fromkeys(ROLES, "bearish")), judged("BULLISH", 80))
    assert out["vote_decision"] in ("SELL", "STRONG_SELL") and out["decision"] == "NO_TRADE"
    assert "leans the other way" in out["reasoning"][0]


def test_judge_neutral_or_no_trade_is_respected():
    bulls = team(dict.fromkeys(ROLES, "bullish"), conf=80)
    assert run(bulls, judged("NEUTRAL"))["decision"] == "NEUTRAL_WAIT"
    assert run(bulls, judged("NO_TRADE"))["decision"] == "NO_TRADE"


def test_judge_unavailable_falls_back_to_the_vote():
    out = run(team(dict.fromkeys(ROLES, "bullish"), conf=50), {"status": "error", "detail": "unavailable"})
    assert out["decision"] == "BUY" and "unavailable" in out["reasoning"][0]
    assert out["judge_direction"] is None


def test_risk_officer_veto_blocks_the_trade():
    bulls = team(dict.fromkeys(ROLES, "bullish"), conf=80)
    poor_rr = RISK | {"long": {"stop": 3670.0, "target": 3720.0, "rr": 0.67}}
    out = run(bulls, judged("BULLISH", 75), risk=poor_rr)
    assert out["pre_veto_decision"] == "STRONG_BUY" and out["decision"] == "NO_TRADE"
    assert out["risk_status"] == "vetoed" and not out["approved"]
    assert out["veto_reasons"] == ["long reward:risk 0.67 is below the minimum 1.5"]
    assert out["trade_plan"]["side"] == "long"  # the vetoed proposal is kept for the record

    for risk, ctx, word in (
        (RISK | {"hours_to_next_high_impact": 1.0}, CTX, "blackout"),
        (RISK | {"atr_percentile_h4": 97.0}, CTX, "volatility"),
        (RISK, CTX | {"risk_officer_assessment": "unacceptable"}, "Risk Officer"),
        (RISK | {"long": {"stop": 3670.0, "target": None, "rr": None}}, CTX, "cannot be measured"),
    ):
        out = run(bulls, judged("BULLISH", 75), risk=risk, ctx=ctx)
        assert out["decision"] == "NO_TRADE" and word in out["veto_reasons"][0], word


def test_risk_officer_rating_alone_does_not_veto_when_disabled():
    bulls = team(dict.fromkeys(ROLES, "bullish"), conf=80)
    cfg = CFG | {"risk_officer_can_veto": False}
    out = run(bulls, judged("BULLISH", 75), ctx=CTX | {"risk_officer_assessment": "unacceptable"}, cfg=cfg)
    assert out["approved"]


def test_short_side_uses_its_own_reward_risk():
    bears = team(dict.fromkeys(ROLES, "bearish"), conf=80)
    out = run(
        bears, judged("BEARISH", 75), risk=RISK | {"short": {"stop": 3730.0, "target": 3680.0, "rr": 0.67}}
    )
    assert out["decision"] == "NO_TRADE" and "short reward:risk" in out["veto_reasons"][0]


def test_no_valid_opportunity():
    # Everyone neutral: nothing to trade, so no plan and no risk review.
    out = run(team({}), judged("NEUTRAL", 50))
    assert out["decision"] == "NEUTRAL_WAIT" and out["trade_plan"] is None and not out["approved"]


@pytest.mark.parametrize(
    ("ctx", "word"),
    [
        (CTX | {"critical_news": ["Fed announces emergency rate cut (Reuters)"]}, "critical news"),
        (CTX | {"stale_at_decision": "latest quote is 900 s old"}, "stale"),
        (CTX | {"quality_ok": False, "data_quality": "warning"}, "data quality"),
    ],
)
def test_gates_force_no_trade_regardless_of_votes(ctx, word):
    out = run(team(dict.fromkeys(ROLES, "bullish"), conf=90), judged("BULLISH", 90), ctx=ctx)
    assert out["decision"] == "NO_TRADE" and out["pre_veto_decision"] == "NO_TRADE"
    assert word in out["no_trade_reasons"][0] and not out["approved"]


def test_data_quality_reason_names_the_inputs():
    ctx = CTX | {
        "quality_ok": False,
        "data_quality": "warning",
        "data_issues": ["candles_M5:stale", "news:none"],
    }
    out = run(team(dict.fromkeys(ROLES, "bullish"), conf=90), judged("BULLISH", 90), ctx=ctx)
    assert out["no_trade_reasons"][0] == (
        "data quality 'warning' is below the minimum 'valid' (candles_M5:stale, news:none)"
    )
    # A decision stored before the inputs were recorded keeps its exact wording (still reproducible).
    old = run(
        team(dict.fromkeys(ROLES, "bullish"), conf=90), judged("BULLISH", 90), ctx=ctx | {"data_issues": None}
    )
    assert old["no_trade_reasons"][0] == "data quality 'warning' is below the minimum 'valid'"


def test_model_unavailable_everyone_withdrawn():
    bs = [ballot(r, "withdrawn", conf=None, note="no valid report") for r in ROLES]
    out = run(bs, None)
    assert out["aggregate"]["voters"] == 0 and out["aggregate"]["score"] is None
    assert out["decision"] == "NO_TRADE" and any("valid votes" in r for r in out["no_trade_reasons"])


def test_reproducible_from_stored_json():
    inputs = {
        "ballots": team({"technical": "bullish", "fundamental": "bearish", "quant": "bullish"}, conf=63),
        "config": CFG,
        "judge": judged("BULLISH", 66),
        "risk": RISK,
        "context": CTX,
    }
    first = decision.compute(inputs)
    again = decision.compute(json.loads(json.dumps(inputs)))
    assert first == again
    assert decision.compute(inputs)["votes"] == first["votes"]


@pytest.mark.parametrize(
    ("score", "grade"),
    [
        (0.6, "STRONG_BUY"),
        (0.25, "BUY"),
        (0.2499, "NEUTRAL_WAIT"),
        (-0.25, "SELL"),
        (-0.7, "STRONG_SELL"),
        (None, "NO_TRADE"),
    ],
)
def test_grade_thresholds(score, grade):
    assert voting.grade(score, CFG) == grade
