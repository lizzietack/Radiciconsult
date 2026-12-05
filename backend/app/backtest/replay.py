"""Decision replay: the team's real stored decisions, recomputed under other settings (pure).

Every decision stores the exact inputs it was computed from (analyst ballots, Claude's verdict, the risk
numbers, the context and the settings). Replaying changes only the settings and runs the same
`decision.compute`, so the analysts' and Claude's judgements are the real ones; nothing is re-asked of a
model. Both the original and the replayed approvals are then traded by the same simulator on stored H1
bars, so the two results are comparable with each other (not with the live paper account, which fills on
quotes and M5 bars).
"""

import copy
from datetime import datetime

from app.backtest.engine import Params, Result, Sim, report
from app.consensus import decision
from app.paper import engine as pe
from app.predictions import horizons

# Settings a replay may change: settings key -> key in a decision's stored config.
CONFIG_KEYS = {
    "consensus_threshold": "threshold",
    "consensus_strong_threshold": "strong_threshold",
    "consensus_strong_judge_confidence": "strong_judge_confidence",
    "consensus_max_disagreement": "max_disagreement",
    "consensus_min_voters": "min_voters",
    "risk_min_rr": "min_rr",
    "risk_event_blackout_hours": "event_blackout_hours",
    "risk_officer_can_veto": "risk_officer_can_veto",
    "risk_min_data_quality": "min_data_quality",
}


def replay_inputs(inputs: dict, overrides: dict) -> dict:
    """The stored inputs with the overridden settings applied. `overrides` uses settings names."""
    x = copy.deepcopy(inputs)
    for k, ck in CONFIG_KEYS.items():
        if k in overrides:
            x["config"][ck] = overrides[k]
    if "risk_min_data_quality" in overrides and "data_quality" in x.get("context", {}):
        allowed = {"valid"} if overrides["risk_min_data_quality"] == "valid" else {"valid", "warning"}
        x["context"]["quality_ok"] = x["context"]["data_quality"] in allowed
    mult = overrides.get("risk_stop_atr_multiple")
    r = x.get("risk", {})
    if mult is not None and r.get("price") is not None and r.get("atr_h4"):
        stop = mult * r["atr_h4"]
        price = r["price"]
        r["stop_distance"] = stop
        for side, sign in (("long", 1), ("short", -1)):
            leg = r.get(side)
            if leg:
                leg["stop"] = price - sign * stop
                tgt = leg.get("target")
                leg["rr"] = sign * (tgt - price) / stop if tgt is not None else None
    return x


def hold_hours(plan: dict | None, default: float) -> float:
    h = horizons.normalize((plan or {}).get("horizon"))
    return float(horizons.HOURS[h]) if h else default


def run(decisions: list[dict], overrides: dict, h1: list[pe.Bar], p: Params, p_original: Params) -> dict:
    """decisions: stored consensus rows as dicts (id, created_at, decision, approved, trade_plan, inputs),
    oldest first. p: simulator settings for the replay; p_original: for the original approvals."""
    rows, tracks = [], {"original": (Result(), p_original), "replayed": (Result(), p)}
    sims = {k: Sim(h1, prm, res) for k, (res, prm) in tracks.items()}
    changed = failed = 0
    for d in decisions:
        t: datetime = d["created_at"]
        try:
            out = decision.compute(replay_inputs(d["inputs"], overrides))
        except (KeyError, TypeError, ValueError, AssertionError) as e:
            failed += 1
            rows.append(
                {"id": d["id"], "at": t.isoformat(), "original": d["decision"], "error": str(e)[:200]}
            )
            continue
        new = out["decision"]
        changed += new != d["decision"]
        rows.append(
            {
                "id": d["id"],
                "at": t.isoformat(),
                "original": d["decision"],
                "replayed": new,
                "changed": new != d["decision"],
                "why": (out["veto_reasons"] or out["no_trade_reasons"] or [""])[0],
            }
        )
        for name, plan, approved in (
            ("original", d["trade_plan"], d["approved"]),
            ("replayed", out["trade_plan"], out["approved"]),
        ):
            if approved and plan:
                sims[name].decide(
                    t,
                    plan["side"],
                    plan,
                    hold_hours(plan, tracks[name][1].max_hold_hours),
                    {"decision_id": d["id"]},
                )
    for s in sims.values():
        s.finish()
    return {
        "decisions": rows,
        "changed": changed,
        "could_not_replay": failed,
        "original": report(tracks["original"][0], p_original, h1),
        "replayed": report(tracks["replayed"][0], p, h1),
    }
