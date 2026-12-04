"""Settings that can be changed from the dashboard without a restart.

Only the settings listed in EDITABLE can be changed, each within fixed bounds. The value from .env stays the
default; a change is stored in app_settings (OVERRIDES_KEY) and every change is written to the append-only
settings_changes table. Each process applies the stored changes to its settings object before a task runs and
before an API request (at most every few seconds), so a change reaches the workers within about a minute.

Safety settings are deliberately absent: the trading mode, API keys, provider choice and anything else that
needs a restart can only be changed in .env.
"""

import logging
import time
from dataclasses import dataclass
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.core.config import get_settings

log = logging.getLogger("app.settings")
OVERRIDES_KEY = "settings.overrides"
SYNC_SECONDS = 5.0


@dataclass(frozen=True)
class Spec:
    group: str
    label: str
    help: str
    kind: str  # number | int | bool | choice
    min: float | None = None
    max: float | None = None
    unit: str = ""
    choices: tuple[str, ...] = ()


GROUPS = {
    "risk": "Risk limits",
    "consensus": "Consensus engine",
    "paper": "Paper trading costs and limits",
    "cost": "Analysis and cost control",
}

EDITABLE: dict[str, Spec] = {
    # Risk
    "risk_per_trade_pct": Spec(
        "risk", "Risk per trade", "Share of the account lost if the stop is hit.", "number", 0.1, 5, "%"
    ),
    "risk_stop_atr_multiple": Spec(
        "risk", "Stop distance", "Stop placed this many H4 ATRs from entry.", "number", 0.5, 5, "× ATR"
    ),
    "risk_min_rr": Spec(
        "risk", "Minimum reward:risk", "A proposal below this is vetoed.", "number", 1, 5, ": 1"
    ),
    "risk_event_blackout_hours": Spec(
        "risk", "Event blackout", "No new trade this close to a high-impact release.", "number", 0, 12, "h"
    ),
    "risk_min_data_quality": Spec(
        "risk",
        "Lowest data quality to trade on",
        "'valid' blocks trades on snapshots with warnings; 'warning' allows them.",
        "choice",
        choices=("valid", "warning"),
    ),
    "risk_officer_can_veto": Spec(
        "risk", "Risk Officer can veto", "Its 'unacceptable' rating blocks the trade.", "bool"
    ),
    # Consensus
    "consensus_threshold": Spec(
        "consensus", "BUY / SELL threshold", "Weighted vote needed for a trade.", "number", 0.05, 0.9
    ),
    "consensus_strong_threshold": Spec(
        "consensus",
        "STRONG threshold",
        "Weighted vote needed for STRONG BUY / SELL (above the threshold).",
        "number",
        0.1,
        1,
    ),
    "consensus_strong_judge_confidence": Spec(
        "consensus",
        "Claude's confidence for STRONG",
        "Claude must also be at least this confident.",
        "int",
        50,
        100,
        "%",
    ),
    "consensus_max_disagreement": Spec(
        "consensus",
        "Maximum disagreement",
        "Above this the decision is NO TRADE (0 = all agree, 1 = even split).",
        "number",
        0.2,
        1,
    ),
    "consensus_min_voters": Spec(
        "consensus", "Minimum valid votes", "Fewer valid analyst votes = NO TRADE.", "int", 1, 9
    ),
    "critical_news_min_relevance": Spec(
        "consensus",
        "Critical news relevance",
        "News this relevant arriving mid-run forces NO TRADE.",
        "int",
        1,
        10,
    ),
    # Paper
    "paper_spread_usd": Spec(
        "paper", "Spread", "Used when the price source has no bid/ask.", "number", 0, 5, "$/oz"
    ),
    "paper_slippage_usd": Spec("paper", "Slippage", "Per fill, against you.", "number", 0, 5, "$/oz"),
    "paper_commission_per_oz": Spec("paper", "Commission", "Per side.", "number", 0, 5, "$/oz"),
    "paper_swap_long_per_oz": Spec(
        "paper", "Swap, long", "Cost per night held long.", "number", -5, 5, "$/oz"
    ),
    "paper_swap_short_per_oz": Spec(
        "paper", "Swap, short", "Cost per night held short.", "number", -5, 5, "$/oz"
    ),
    "paper_latency_seconds": Spec(
        "paper", "Order delay", "Fill at the first price this long after the order.", "number", 0, 120, "s"
    ),
    "paper_tp_trade_through_usd": Spec(
        "paper",
        "Target trade-through",
        "A target fills only once price passes it by this much.",
        "number",
        0,
        5,
        "$",
    ),
    "paper_order_ttl_minutes": Spec("paper", "Unfilled order expires after", "", "int", 1, 240, "min"),
    "paper_signal_max_age_minutes": Spec(
        "paper",
        "Decision too old after",
        "An approved decision older than this is not traded.",
        "int",
        1,
        240,
        "min",
    ),
    "paper_max_hold_hours": Spec(
        "paper",
        "Maximum hold without a horizon",
        "Used only when the decision states no horizon.",
        "number",
        1,
        336,
        "h",
    ),
    "paper_max_leverage": Spec(
        "paper", "Maximum leverage", "Position value capped at equity × this.", "number", 1, 50, "×"
    ),
    # Cost control
    "claude_judge_max_calls_per_day": Spec(
        "cost", "Claude calls per day", "Hard cap on Claude's verdicts per UTC day.", "int", 1, 200
    ),
    "debate_enabled": Spec(
        "cost", "Debate", "Analysts debate when they disagree (costs model calls).", "bool"
    ),
    "debate_max_rounds": Spec("cost", "Debate rounds", "Maximum rounds per run.", "int", 1, 4),
    "debate_token_budget": Spec(
        "cost", "Debate token budget", "Tokens across all debate calls in a run.", "int", 5_000, 400_000
    ),
}


def check(key: str, value: Any, current: dict[str, Any]) -> Any:
    """Validate one value; `current` is every editable setting's effective value (for cross-field rules)."""
    spec = EDITABLE.get(key)
    if spec is None:
        raise KeyError(key)
    if spec.kind == "bool":
        if not isinstance(value, bool):
            raise ValueError("must be true or false")
    elif spec.kind == "choice":
        if value not in spec.choices:
            raise ValueError(f"must be one of {', '.join(spec.choices)}")
    else:
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise ValueError("must be a number")
        if spec.kind == "int":
            if int(value) != value:
                raise ValueError("must be a whole number")
            value = int(value)
        else:
            value = float(value)
        if value < spec.min or value > spec.max:
            raise ValueError(f"must be between {spec.min:g} and {spec.max:g}")
    after = {**current, key: value}
    if after["consensus_strong_threshold"] <= after["consensus_threshold"]:
        raise ValueError("the STRONG threshold must be above the BUY / SELL threshold")
    return value


# ---------- applying stored changes to this process ----------

_env: dict[str, Any] = {}  # key -> the .env value, for every key this process has overridden
_last_sync = 0.0


def env_value(key: str) -> Any:
    return _env.get(key, getattr(get_settings(), key))


def stored(db: Session) -> dict[str, Any]:
    from app.models import AppSetting

    row = db.get(AppSetting, OVERRIDES_KEY)
    raw = dict(row.value) if row and isinstance(row.value, dict) else {}
    return {k: v for k, v in raw.items() if k in EDITABLE}


def apply(overrides: dict[str, Any]) -> None:
    s = get_settings()
    for k, v in overrides.items():
        if k not in _env:
            _env[k] = getattr(s, k)
        setattr(s, k, v)
    for k in [k for k in _env if k not in overrides]:
        setattr(s, k, _env.pop(k))


def sync(force: bool = False) -> None:
    """Apply the stored changes to this process's settings. Never raises: on failure the last values stay."""
    global _last_sync
    if not force and time.monotonic() - _last_sync < SYNC_SECONDS:
        return
    try:
        from app.db.session import session_scope

        with session_scope() as db:
            apply(stored(db))
        _last_sync = time.monotonic()
    except Exception:
        log.warning("could not load dashboard settings; keeping the current values", exc_info=True)


def effective() -> dict[str, Any]:
    s = get_settings()
    return {k: getattr(s, k) for k in EDITABLE}


# ---------- changing ----------


def change(db: Session, key: str, value: Any = None, reset: bool = False, source: str = "dashboard") -> dict:
    """Set (or reset to the .env value) one setting, record it, and apply it here. Commits."""
    from app.models import AppSetting, SettingChangeRow

    if key not in EDITABLE:
        raise KeyError(key)
    apply(stored(db))  # start from what is stored now
    current = effective()
    new = env_value(key) if reset else value
    new = check(key, new, current)
    old = current[key]
    overrides = stored(db)
    if reset:
        overrides.pop(key, None)
    else:
        overrides[key] = new
    row = db.get(AppSetting, OVERRIDES_KEY)
    if row is None:
        db.add(AppSetting(key=OVERRIDES_KEY, value=overrides))
    else:
        row.value = overrides
    if old != new or reset:
        db.add(
            SettingChangeRow(
                key=key,
                old_value={"v": old},
                new_value={"v": new},
                action="reset" if reset else "set",
                source=source,
            )
        )
    db.commit()
    apply(overrides)
    return item(key)


def item(key: str) -> dict:
    spec = EDITABLE[key]
    value = getattr(get_settings(), key)
    default = env_value(key)
    return {
        "key": key,
        "group": spec.group,
        "label": spec.label,
        "help": spec.help,
        "kind": spec.kind,
        "min": spec.min,
        "max": spec.max,
        "unit": spec.unit,
        "choices": list(spec.choices),
        "value": value,
        "default": default,
        "changed": key in _env,
    }


def history(db: Session, limit: int = 50) -> list[dict]:
    from app.models import SettingChangeRow

    rows = db.scalars(select(SettingChangeRow).order_by(desc(SettingChangeRow.changed_at)).limit(limit)).all()
    return [
        {
            "id": str(r.id),
            "changed_at": r.changed_at.isoformat(),
            "key": r.key,
            "label": EDITABLE[r.key].label if r.key in EDITABLE else r.key,
            "old": r.old_value.get("v"),
            "new": r.new_value.get("v"),
            "action": r.action,
            "source": r.source,
        }
        for r in rows
    ]
