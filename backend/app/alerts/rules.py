"""The alert rules: what each one watches, its default settings, and the stored overrides.

Settings are stored in app_settings under ALERT_RULES_KEY as {rule: {"enabled": bool, <param>: value}}
and merged over the defaults here, so a new parameter added in code gets its default automatically.
"""

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from app.models import AppSetting

ALERT_RULES_KEY = "alerts.rules"
SEVERITIES = ("info", "warning", "critical")


@dataclass(frozen=True)
class Param:
    kind: str  # number | int | bool | choice | list
    label: str
    min: float | None = None
    max: float | None = None
    choices: tuple[str, ...] = ()


@dataclass(frozen=True)
class Rule:
    key: str
    label: str
    description: str
    params: dict[str, Param] = field(default_factory=dict)
    defaults: dict[str, Any] = field(default_factory=dict)
    enabled: bool = True


RULES: dict[str, Rule] = {
    r.key: r
    for r in (
        Rule(
            "economic_event",
            "Major economic announcements",
            "A scheduled release of the chosen importance is about to happen, and again when its actual "
            "figure is published (if the calendar provider supplies one).",
            {
                "min_importance": Param("choice", "Importance", choices=("high", "medium")),
                "lead_minutes": Param("int", "Warn this many minutes before", 5, 240),
            },
            {"min_importance": "high", "lead_minutes": 30},
        ),
        Rule(
            "breaking_news",
            "Breaking geopolitical news",
            "A headline tagged with one of the chosen topics was published recently. Topic tags are a "
            "keyword match on the headline, not an assessment of market impact.",
            {
                "topics": Param(
                    "list",
                    "Topics",
                    choices=(
                        "geopolitics",
                        "fed",
                        "inflation",
                        "labour",
                        "central_banks",
                        "gold",
                        "dollar",
                        "yields",
                    ),
                ),
                "max_age_minutes": Param("int", "Published within (minutes)", 10, 1440),
                "max_per_scan": Param("int", "At most this many per minute", 1, 20),
            },
            {"topics": ["geopolitics"], "max_age_minutes": 90, "max_per_scan": 5},
        ),
        Rule(
            "price_move",
            "Significant XAUUSD moves",
            "Gold moved at least the chosen percentage between two 5-minute closes this far apart.",
            {
                "threshold_pct": Param("number", "Move of at least (%)", 0.05, 10),
                "window_minutes": Param("int", "Within (minutes)", 5, 1440),
            },
            {"threshold_pct": 0.5, "window_minutes": 60},
        ),
        Rule(
            "structure_change",
            "Market structure changes",
            "The swing-based trend (higher highs and lows = up, lower = down, otherwise range) changed on "
            "a chosen timeframe after a bar closed.",
            {"timeframes": Param("list", "Timeframes", choices=("M15", "H1", "H4", "D1", "W1"))},
            {"timeframes": ["H4", "D1"]},
        ),
        Rule(
            "consensus_change",
            "Consensus changes",
            "The Consensus Centre's final decision differs from the previous run's.",
            {"ignore_no_trade_wait": Param("bool", "Treat NO TRADE and NEUTRAL WAIT as the same")},
            {"ignore_no_trade_wait": True},
        ),
        Rule(
            "high_disagreement",
            "High analyst disagreement",
            "The weighted disagreement between analysts (0 = all agree, 1 = split evenly between bullish and "
            "bearish) reached the threshold.",
            {"threshold": Param("number", "Disagreement of at least", 0.1, 1)},
            {"threshold": 0.6},
        ),
        Rule(
            "invalidated",
            "Invalidated trading hypotheses",
            "Claude's current directional call is proven wrong: a 5-minute close beyond the price level in "
            "its stated invalidation (or, if it names none, the trade plan's stop) before its horizon ended.",
        ),
        Rule(
            "data_feed",
            "Stalled price feeds and workers",
            "A switched-on market's prices stopped arriving while its market is open (for forex, usually "
            "MetaTrader 5 or the bridge window was closed), or a background worker stopped reporting. One "
            "alert per stall.",
            {
                "max_quote_age_minutes": Param("int", "Prices older than (minutes)", 5, 240),
                "max_worker_silence_minutes": Param("int", "Worker silent for (minutes)", 3, 240),
            },
            {"max_quote_age_minutes": 20, "max_worker_silence_minutes": 10},
        ),
        Rule(
            "paper_trade",
            "Paper trade entries and exits",
            "The paper account opened or closed a position, or refused an approved decision.",
            {"include_rejected": Param("bool", "Also alert on refused orders")},
            {"include_rejected": True},
        ),
    )
}

DEFAULT_SEVERITY = {
    "economic_event": "warning",
    "breaking_news": "warning",
    "price_move": "warning",
    "structure_change": "info",
    "consensus_change": "info",
    "high_disagreement": "info",
    "invalidated": "critical",
    "paper_trade": "info",
    "data_feed": "warning",
}


def _stored(db: Session) -> dict:
    row = db.get(AppSetting, ALERT_RULES_KEY)
    return dict(row.value) if row and isinstance(row.value, dict) else {}


def config(db: Session) -> dict[str, dict]:
    """Every rule's effective settings: defaults, then stored overrides for known parameters."""
    stored = _stored(db)
    out = {}
    for key, rule in RULES.items():
        s = stored.get(key) or {}
        cfg = {"enabled": bool(s.get("enabled", rule.enabled)), **rule.defaults}
        for p in rule.params:
            if p in s:
                cfg[p] = s[p]
        out[key] = cfg
    return out


def _check(rule: Rule, name: str, value: Any) -> Any:
    p = rule.params.get(name)
    if p is None:
        raise ValueError(f"{rule.key} has no setting {name!r}")
    if p.kind == "bool":
        if not isinstance(value, bool):
            raise ValueError(f"{name} must be true or false")
        return value
    if p.kind in ("number", "int"):
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise ValueError(f"{name} must be a number")
        if p.kind == "int" and int(value) != value:
            raise ValueError(f"{name} must be a whole number")
        if (p.min is not None and value < p.min) or (p.max is not None and value > p.max):
            raise ValueError(f"{name} must be between {p.min:g} and {p.max:g}")
        return int(value) if p.kind == "int" else float(value)
    if p.kind == "choice":
        if value not in p.choices:
            raise ValueError(f"{name} must be one of {', '.join(p.choices)}")
        return value
    if p.kind == "list":
        if not isinstance(value, list) or not value or any(v not in p.choices for v in value):
            raise ValueError(f"{name} must be a non-empty list drawn from {', '.join(p.choices)}")
        return sorted(set(value), key=p.choices.index)
    raise ValueError(f"unknown setting type {p.kind}")


def update(db: Session, key: str, patch: dict) -> dict:
    """Validate and store a change to one rule; returns its new effective settings."""
    rule = RULES.get(key)
    if rule is None:
        raise KeyError(key)
    clean: dict[str, Any] = {}
    for name, value in patch.items():
        if name == "enabled":
            if not isinstance(value, bool):
                raise ValueError("enabled must be true or false")
            clean["enabled"] = value
        else:
            clean[name] = _check(rule, name, value)
    stored = _stored(db)
    stored[key] = {**(stored.get(key) or {}), **clean}
    row = db.get(AppSetting, ALERT_RULES_KEY)
    if row is None:
        db.add(AppSetting(key=ALERT_RULES_KEY, value=stored))
    else:
        row.value = stored
    db.commit()
    return config(db)[key]


def describe(db: Session) -> list[dict]:
    cfg = config(db)
    return [
        {
            "key": r.key,
            "label": r.label,
            "description": r.description,
            "severity": DEFAULT_SEVERITY[r.key],
            "settings": cfg[r.key],
            "defaults": {"enabled": r.enabled, **r.defaults},
            "params": {
                n: {
                    "kind": p.kind,
                    "label": p.label,
                    "min": p.min,
                    "max": p.max,
                    "choices": list(p.choices),
                }
                for n, p in r.params.items()
            },
        }
        for r in RULES.values()
    ]
