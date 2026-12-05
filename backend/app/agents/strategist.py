"""Chief Market Strategist: reads the other eight reports, reports disagreements honestly.

A deterministic tally is computed first and given to the model. Validation refuses a synthesis that hides
a split (bullish and bearish analysts both present but no disagreement listed, or a claimed strong
consensus the tally does not show).
"""

from typing import Literal

from pydantic import BaseModel, ValidationError

from app.agents.analyst import COMMON_RULES, peer_summary
from app.agents.roles import SPECIALISTS, STRATEGIST, market_label
from app.analysis.evidence import Catalogue
from app.core.config import get_settings
from app.llm.router import InvalidOutput, Router, RouteResult

ROLE_KEYS = [r.key for r in SPECIALISTS] + ["risk"]


def tally(reports: list[dict]) -> dict:
    t: dict = {"bullish": [], "bearish": [], "neutral": [], "withdrawn": []}
    for r in reports:
        if r["role"] == "risk":
            continue  # the Risk Officer has no directional view
        t[r["bias"] if r["status"] == "ok" else "withdrawn"].append(r["role"])
    voting = len(t["bullish"]) + len(t["bearish"]) + len(t["neutral"])
    top = max(len(t["bullish"]), len(t["bearish"]), len(t["neutral"]))
    t["split"] = bool(t["bullish"]) and bool(t["bearish"])
    t["agreement"] = round(top / voting, 2) if voting else None
    t["counts"] = {k: len(t[k]) for k in ("bullish", "bearish", "neutral", "withdrawn")}
    return t


class Disagreement(BaseModel):
    roles: list[str]
    topic: str
    evidence_ids: list[str]


class Challenge(BaseModel):
    role: str
    issue: str


class Synthesis(BaseModel):
    summary: str
    bias: Literal["bullish", "bearish", "neutral"]
    confidence: int
    consensus_strength: Literal["strong", "moderate", "weak", "split"]
    disagreements: list[Disagreement]
    challenges: list[Challenge]
    further_investigation: list[str]


def schema(ids: list[str]) -> dict:
    roles = {"type": "string", "enum": ROLE_KEYS}
    return {
        "type": "object",
        "properties": {
            "summary": {"type": "string"},
            "bias": {"type": "string", "enum": ["bullish", "bearish", "neutral"]},
            "confidence": {"type": "integer", "description": "0-100"},
            "consensus_strength": {"type": "string", "enum": ["strong", "moderate", "weak", "split"]},
            "disagreements": {
                "type": "array",
                "maxItems": 4,
                "items": {
                    "type": "object",
                    "properties": {
                        "roles": {"type": "array", "items": roles},
                        "topic": {"type": "string"},
                        "evidence_ids": {
                            "type": "array",
                            "items": {"type": "string", "enum": ids or ["none"]},
                        },
                    },
                    "required": ["roles", "topic", "evidence_ids"],
                    "additionalProperties": False,
                },
            },
            "challenges": {
                "type": "array",
                "maxItems": 4,
                "items": {
                    "type": "object",
                    "properties": {"role": roles, "issue": {"type": "string"}},
                    "required": ["role", "issue"],
                    "additionalProperties": False,
                },
            },
            "further_investigation": {"type": "array", "items": {"type": "string"}, "maxItems": 3},
        },
        "required": [
            "summary",
            "bias",
            "confidence",
            "consensus_strength",
            "disagreements",
            "challenges",
            "further_investigation",
        ],
        "additionalProperties": False,
    }


def validator(ids: set[str], t: dict):
    def check(text: str) -> Synthesis:
        try:
            s = Synthesis.model_validate_json(text)
        except ValidationError as e:
            raise InvalidOutput(f"does not match the schema: {str(e)[:400]}") from e
        problems = []
        if not 0 <= s.confidence <= 100:
            problems.append(f"confidence {s.confidence} is outside 0-100")
        bad_roles = sorted({r for d in s.disagreements for r in d.roles if r not in ROLE_KEYS})
        bad_roles += sorted({c.role for c in s.challenges if c.role not in ROLE_KEYS})
        if bad_roles:
            problems.append(f"unknown roles {bad_roles}")
        unknown = sorted({i for d in s.disagreements for i in d.evidence_ids if i not in ids and i != "none"})
        if unknown:
            problems.append(f"unknown evidence ids {unknown}")
        if t["split"] and not s.disagreements:
            problems.append(
                f"the team is split (bullish: {t['bullish']}, bearish: {t['bearish']}) but no disagreement is listed"
            )
        if t["split"] and s.consensus_strength == "strong":
            problems.append("consensus cannot be 'strong' when bullish and bearish analysts disagree")
        if problems:
            raise InvalidOutput("; ".join(problems))
        return s

    return check


def synthesise(reports: list[dict], cat: Catalogue, router: Router) -> tuple[dict, dict]:
    t = tally(reports)
    ids = sorted({i for r in reports if r["status"] == "ok" for i in r.get("evidence_ids", [])})
    cited = "\n".join(f"[{i}] {cat.facts[i].statement}" for i in ids if i in cat.facts)
    system = COMMON_RULES.format(
        title=STRATEGIST.title, mandate=STRATEGIST.mandate, market=market_label(cat.instrument)
    )
    user = f"""Instrument: {cat.instrument}. Current price: {cat.price}.

<tally computed_by="code">{t["counts"]}; bullish: {t["bullish"]}; bearish: {t["bearish"]}; neutral: \
{t["neutral"]}; withdrawn: {t["withdrawn"]}; agreement {t["agreement"]}</tally>

<analyst_reports>
{peer_summary(reports)}
</analyst_reports>

<evidence_cited_by_analysts>
{cited or "none"}
</evidence_cited_by_analysts>

Write the strategist's synthesis as JSON. List every material disagreement with the roles on each side \
and the evidence ids at stake. In challenges, name any conclusion its cited evidence does not support."""
    base = {"role": "strategist"}
    if not any(r["status"] == "ok" for r in reports):
        res = RouteResult(ok=False, errors=["no analyst produced a valid report"])
    else:
        res = router.complete(
            "strategist",
            system,
            [{"role": "user", "content": user}],
            schema(ids),
            validator(set(ids), t),
            max_tokens=get_settings().llm_max_output_tokens,
        )
    base |= {
        "model_id": res.model.id if res.model else None,
        "served_model": res.served_model,
        "attempts": res.attempts,
    }
    if not res.ok:
        return base | {
            "status": "withdrawn",
            "bias": "withdrawn",
            "summary": "No valid synthesis: " + (res.errors[-1] if res.errors else "unknown error"),
            "error": " | ".join(res.errors)[:4000],
            "extra": {"tally": t},
        }, t
    s: Synthesis = res.value
    ev = sorted({i for d in s.disagreements for i in d.evidence_ids if i in cat.facts})
    return base | {
        "status": "ok",
        "bias": s.bias,
        "confidence": s.confidence,
        "timeframe": STRATEGIST.default_timeframe,
        "summary": s.summary,
        "evidence_ids": ev,
        "extra": {
            "consensus_strength": s.consensus_strength,
            "disagreements": [d.model_dump() for d in s.disagreements],
            "challenges": [c.model_dump() for c in s.challenges],
            "further_investigation": s.further_investigation,
            "tally": t,
        },
        "error": "; ".join(res.errors) or None,
    }, t
