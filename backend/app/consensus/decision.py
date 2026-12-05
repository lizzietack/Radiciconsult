"""Final decision (workflow step 8) and the Risk Officer's veto. Pure functions of stored inputs.

Order:
1. Direction. Claude's verdict decides the direction (decided by the user, 2026-12-03); the weighted
   vote grades its strength and acts as a cross-check:
     BULLISH + vote >= strong threshold + Claude confidence >= CONSENSUS_STRONG_JUDGE_CONFIDENCE -> STRONG_BUY
     BULLISH + vote not opposing                                                                 -> BUY
     BULLISH + vote <= -threshold (the team leans the other way)                               -> NO_TRADE
     NEUTRAL -> NEUTRAL_WAIT; NO_TRADE -> NO_TRADE. Bearish mirrors bullish.
   If Claude's verdict is unavailable, the weighted vote's grade is used and the reasoning says so.
2. No-trade gates, whatever the vote: data quality below the minimum, too few valid votes, disagreement
   above the maximum, critical news during the run, market data stale at decision time.
3. Risk review of a BUY/SELL proposal: reward:risk for that side, event blackout, extreme volatility and
   the Risk Officer's own rating. Any veto turns the decision into NO_TRADE; the database refuses a row
   that is both vetoed and approved.
"""

from app.consensus.voting import GRADES

DIRECTIONAL = ("STRONG_BUY", "BUY", "SELL", "STRONG_SELL")


def _from_judge(judge: dict, agg: dict, cfg: dict, why: list[str]) -> str:
    direction, conf, score = judge["direction"], judge.get("confidence") or 0, agg.get("score")
    if direction == "NO_TRADE":
        why.append("Claude's verdict is NO_TRADE.")
        return "NO_TRADE"
    if direction == "NEUTRAL":
        why.append("Claude's verdict is NEUTRAL: wait.")
        return "NEUTRAL_WAIT"
    sign = 1 if direction == "BULLISH" else -1
    word = ("BUY", "STRONG_BUY") if sign > 0 else ("SELL", "STRONG_SELL")
    if score is None:
        why.append(f"Claude's verdict is {direction}; there is no valid team vote to grade it.")
        return word[0]
    aligned = sign * score
    if aligned <= -cfg["threshold"]:
        why.append(
            f"Claude's verdict is {direction}, but the weighted team vote ({score:+.2f}) leans the other "
            f"way beyond {cfg['threshold']}: the conflict is treated as no trade."
        )
        return "NO_TRADE"
    if aligned >= cfg["strong_threshold"] and conf >= cfg["strong_judge_confidence"]:
        why.append(
            f"Claude's verdict is {direction} at {conf}% and the weighted vote ({score:+.2f}) is past the "
            f"strong threshold {cfg['strong_threshold']}."
        )
        return word[1]
    why.append(f"Claude's verdict is {direction} at {conf}%; the weighted vote is {score:+.2f}.")
    return word[0]


def _plan(side: str, risk: dict, judge: dict | None) -> dict | None:
    leg = risk.get(side)
    if not leg or risk.get("price") is None:
        return None
    return {
        "side": side,
        "entry": risk["price"],
        "stop": leg["stop"],
        "target": leg["target"],
        "reward_risk": leg["rr"],
        "stop_distance": risk.get("stop_distance"),
        "position_oz": risk.get("position_oz"),
        # Only in runs made since forex and crypto were added; older stored decisions recompute unchanged.
        **({"unit": risk["unit"]} if "unit" in risk else {}),
        "risk_usd": risk.get("risk_usd"),
        "notional_usd": risk.get("notional_usd"),
        "invalidation": (judge or {}).get("invalidation"),
        "horizon": (judge or {}).get("horizon"),
    }


def _review(plan: dict | None, side: str, risk: dict, ctx: dict, cfg: dict) -> list[str]:
    if plan is None:
        return ["the risk engine has no price or ATR, so the trade cannot be sized"]
    vetoes = []
    rr = plan["reward_risk"]
    if rr is None:
        vetoes.append(
            f"no {'resistance' if side == 'long' else 'support'} level: reward:risk cannot be measured"
        )
    elif rr < cfg["min_rr"]:
        vetoes.append(f"{side} reward:risk {rr:.2f} is below the minimum {cfg['min_rr']}")
    hrs = risk.get("hours_to_next_high_impact")
    if hrs is not None and hrs <= cfg["event_blackout_hours"]:
        vetoes.append(
            f"high-impact event in {hrs:.1f} h, inside the {cfg['event_blackout_hours']} h blackout"
        )
    pct = risk.get("atr_percentile_h4")
    if pct is not None and pct >= cfg["extreme_vol_percentile"]:
        vetoes.append(f"H4 volatility at the {pct:.0f}th percentile")
    if cfg["risk_officer_can_veto"] and ctx.get("risk_officer_assessment") == "unacceptable":
        vetoes.append("the Risk Officer rated the risk unacceptable")
    return vetoes


def decide(agg: dict, judge: dict | None, risk: dict, ctx: dict, cfg: dict) -> dict:
    why: list[str] = []
    if judge and judge.get("status") == "ok" and judge.get("direction"):
        base = _from_judge(judge, agg, cfg, why)
    else:
        base = agg["vote_decision"]
        reason = (judge or {}).get("detail") or (judge or {}).get("status") or "not requested"
        why.append(f"Claude's verdict is unavailable ({reason}); the weighted vote alone gives {base}.")

    no_trade = []
    if not ctx.get("quality_ok", False):
        causes = ctx.get("data_issues")  # absent in decisions stored before Phase 5: wording unchanged
        no_trade.append(
            f"data quality '{ctx.get('data_quality')}' is below the minimum '{cfg['min_data_quality']}'"
            + (f" ({', '.join(causes)})" if causes else "")
        )
    if agg["voters"] < cfg["min_voters"]:
        no_trade.append(f"only {agg['voters']} valid votes; at least {cfg['min_voters']} are required")
    if agg.get("disagreement") is not None and agg["disagreement"] > cfg["max_disagreement"]:
        no_trade.append(
            f"analyst disagreement {agg['disagreement']:.2f} is above the maximum {cfg['max_disagreement']}"
        )
    for n in ctx.get("critical_news", []):
        no_trade.append(f"critical news arrived during the analysis: {n}")
    if ctx.get("stale_at_decision"):
        no_trade.append(f"market data became stale during the run: {ctx['stale_at_decision']}")
    pre = "NO_TRADE" if no_trade else base
    why += [f"No trade: {r}." for r in no_trade]

    plan, vetoes, risk_status = None, [], "not_applicable"
    if pre in DIRECTIONAL:
        side = "long" if pre in ("BUY", "STRONG_BUY") else "short"
        plan = _plan(side, risk, judge)
        vetoes = _review(plan, side, risk, ctx, cfg)
        risk_status = "vetoed" if vetoes else "approved"
        why += [f"Risk veto: {v}." for v in vetoes] or [f"Risk review passed for the {side} proposal."]
    decision = "NO_TRADE" if vetoes else pre
    assert decision in GRADES
    return {
        "decision": decision,
        "pre_veto_decision": pre,
        "vote_decision": agg["vote_decision"],
        "judge_direction": (judge or {}).get("direction") if (judge or {}).get("status") == "ok" else None,
        "judge_confidence": (judge or {}).get("confidence") if (judge or {}).get("status") == "ok" else None,
        "risk_status": risk_status,
        "approved": risk_status == "approved",
        "veto_reasons": vetoes,
        "no_trade_reasons": no_trade,
        "trade_plan": plan,
        "reasoning": why,
    }


def config_from_settings() -> dict:
    from app.core.config import get_settings

    s = get_settings()
    return {
        "threshold": s.consensus_threshold,
        "strong_threshold": s.consensus_strong_threshold,
        "strong_judge_confidence": s.consensus_strong_judge_confidence,
        "max_disagreement": s.consensus_max_disagreement,
        "min_voters": s.consensus_min_voters,
        "evidence_target": s.consensus_evidence_target,
        "weight_exponents": dict(s.consensus_weight_exponents),
        "timeframe_relevance": dict(s.consensus_timeframe_relevance),
        "min_rr": s.risk_min_rr,
        "event_blackout_hours": s.risk_event_blackout_hours,
        "extreme_vol_percentile": 95,
        "risk_officer_can_veto": s.risk_officer_can_veto,
        "min_data_quality": s.risk_min_data_quality,
    }


def compute(inputs: dict) -> dict:
    """The whole calculation from stored inputs: used for the decision and to verify it later."""
    from app.consensus.voting import aggregate, weigh

    cfg = inputs["config"]
    votes = weigh(inputs["ballots"], cfg)
    agg = aggregate(votes, cfg)
    return {"votes": votes, "aggregate": agg} | decide(
        agg, inputs.get("judge"), inputs["risk"], inputs["context"], cfg
    )
