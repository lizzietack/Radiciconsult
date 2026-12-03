"""Weighted voting (workflow step 7). Pure functions of their inputs: the same ballots and config always
give the same result, and every input is stored so a decision can be recomputed later.

For specialist i with direction d in {+1, 0, -1} and confidence c in [0, 1]:

    w = accuracy^a * calibration^b * evidence^c * freshness^d * timeframe^e
    score = sum(w * d * c) / sum(w)                       in [-1, 1]
    disagreement = weighted standard deviation of d       in [0, 1]

* accuracy: Beta(1,1) prior on directional hits, (1 + hits) / (2 + n). With no recorded outcomes it is
  0.5 for everyone, so it does not change anyone's weight until Phase 7 records outcomes.
* calibration: 1.0 until outcomes exist (Phase 7).
* evidence: supporting facts, each counted 1/k when k analysts cite it, so one fact cannot confirm a
  direction several times; estimated facts (inferred liquidity zones) count 0.6. Citing opposing facts
  adds 0.5. Divided by CONSENSUS_EVIDENCE_TARGET and clipped to [0.1, 1].
* freshness: 1 - 0.5 x the share of cited facts whose input was stale or missing in the snapshot.
* timeframe: relevance of the analyst's timeframe to the 1-3 day decision (CONSENSUS_TIMEFRAME_RELEVANCE).

AI confidence is the analyst's own stated strength of evidence, not a probability of winning.
"""

import math
from collections import Counter

DIRECTION = {"bullish": 1, "bearish": -1, "neutral": 0}
ESTIMATE_QUALITY = 0.6
OPPOSING_BONUS = 0.5
EVIDENCE_FLOOR = 0.1
GRADES = ("STRONG_BUY", "BUY", "NEUTRAL_WAIT", "SELL", "STRONG_SELL", "NO_TRADE")


def _r(x: float | None, n: int = 6) -> float | None:
    return None if x is None else round(x, n)


def weigh(ballots: list[dict], cfg: dict) -> list[dict]:
    """One vote per ballot, with every weight component. Withdrawn ballots get weight 0."""
    live = [b for b in ballots if b["direction"] in DIRECTION]
    cited_by = Counter(i for b in live for i in set(b["supporting"]))
    exps = cfg["weight_exponents"]
    out = []
    for b in sorted(ballots, key=lambda b: b["role"]):
        base = {
            "role": b["role"],
            "report_id": b.get("report_id"),
            "stage": b["stage"],
            "original_direction": b["original_direction"],
            "direction": b["direction"],
            "confidence": b.get("confidence"),
        }
        if b["direction"] not in DIRECTION:
            out.append(base | {"components": {"excluded": b.get("note") or "withdrawn"}, "weight": 0.0})
            continue
        rel = b.get("reliability") or {"hits": 0, "n": 0}
        accuracy = (1 + rel["hits"]) / (2 + rel["n"])
        cal = b.get("calibration") or {"score": 1.0, "n": 0}
        support = sum(
            (ESTIMATE_QUALITY if i in b.get("estimates", []) else 1.0) / cited_by[i]
            for i in set(b["supporting"])
        )
        raw = support + (OPPOSING_BONUS if b["opposing"] else 0.0)
        evidence = min(1.0, max(EVIDENCE_FLOOR, raw / cfg["evidence_target"]))
        cited = set(b["supporting"]) | set(b["opposing"])
        stale_share = len(set(b.get("stale", [])) & cited) / len(cited) if cited else 0.0
        freshness = 1 - 0.5 * stale_share
        timeframe = cfg["timeframe_relevance"].get(b.get("timeframe") or "", 0.5)
        comps = {
            "accuracy": accuracy,
            "calibration": cal["score"],
            "evidence": evidence,
            "freshness": freshness,
            "timeframe": timeframe,
        }
        w = math.prod(v ** exps.get(k, 1.0) for k, v in comps.items())
        comps = {k: _r(v) for k, v in comps.items()} | {
            "outcomes_recorded": rel["n"],
            "independent_support": _r(support),
            "shared_facts": sorted(i for i in set(b["supporting"]) if cited_by[i] > 1),
            "stale_share": _r(stale_share),
        }
        out.append(base | {"components": comps, "weight": _r(w)})
    return out


def grade(score: float | None, cfg: dict) -> str:
    if score is None:
        return "NO_TRADE"
    if score >= cfg["strong_threshold"]:
        return "STRONG_BUY"
    if score >= cfg["threshold"]:
        return "BUY"
    if score <= -cfg["strong_threshold"]:
        return "STRONG_SELL"
    if score <= -cfg["threshold"]:
        return "SELL"
    return "NEUTRAL_WAIT"


def aggregate(votes: list[dict], cfg: dict) -> dict:
    live = [v for v in votes if v["direction"] in DIRECTION and v["weight"] > 0]
    total = sum(v["weight"] for v in live)
    out = {"voters": len(live), "withdrawn": len(votes) - len(live)}
    if not live or total <= 0:
        return out | {
            "bullish_pct": 0.0,
            "bearish_pct": 0.0,
            "neutral_pct": 0.0,
            "score": None,
            "weighted_confidence": None,
            "disagreement": None,
            "vote_decision": "NO_TRADE",
        }
    pct = {
        k: _r(100 * sum(v["weight"] for v in live if v["direction"] == k) / total, 2)
        for k in ("bullish", "bearish", "neutral")
    }
    d = {v["role"]: DIRECTION[v["direction"]] for v in live}
    c = {v["role"]: (v["confidence"] or 0) / 100 for v in live}
    score = sum(v["weight"] * d[v["role"]] * c[v["role"]] for v in live) / total
    mean_d = sum(v["weight"] * d[v["role"]] for v in live) / total
    var = sum(v["weight"] * (d[v["role"]] - mean_d) ** 2 for v in live) / total
    score = _r(score)
    return out | {
        "bullish_pct": pct["bullish"],
        "bearish_pct": pct["bearish"],
        "neutral_pct": pct["neutral"],
        "score": score,
        "weighted_confidence": _r(100 * sum(v["weight"] * c[v["role"]] for v in live) / total, 2),
        "disagreement": _r(math.sqrt(var)),
        "vote_decision": grade(score, cfg),
    }
