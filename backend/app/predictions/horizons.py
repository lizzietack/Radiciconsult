"""The horizons a judgement can state, and when each one is checked."""

from datetime import datetime, timedelta

HORIZONS = ["4h", "1d", "3d", "1w"]
HOURS = {"4h": 4, "1d": 24, "3d": 72, "1w": 168}
LABEL = {"4h": "4 hours", "1d": "1 day", "3d": "3 days", "1w": "1 week"}
# Judgements stored before fixed horizons were introduced used loose labels; each is checked at the end of
# its stated range (the most generous reading).
LEGACY = {"intraday": "1d", "1-3 days": "3d", "1-2 weeks": "1w"}
DEFAULT = "1d"

PROMPT = (
    'horizon is how long your call should hold: "4h", "1d" (1 day), "3d" or "1w". At the end of it your call '
    "is checked against the real price: a move smaller than about half the average hourly range counts as no "
    "move, so a bullish or bearish call needs a real move in that direction within the horizon, and a neutral "
    "call is right only if the price stays in that band."
)


def normalize(label: str | None) -> str | None:
    if label in HOURS:
        return label
    return LEGACY.get(label or "")


def check_at(made_at: datetime, label: str | None) -> tuple[str, datetime]:
    """(horizon code, when the call is checked). An unknown or missing horizon is checked after 1 day."""
    h = normalize(label) or DEFAULT
    return h, made_at + timedelta(hours=HOURS[h])
