"""Market snapshot builder (workflow steps 1-2: collect + validate).

A snapshot is the single, immutable input bundle an analysis run will read. Its `data_quality`
section states the freshness and validation of every input; status=rejected means no analysis
may proceed on it (the run must end NO_TRADE).

Problems are graded: `blocking` (a required input) makes it rejected; `warnings` (an input the analysts read)
make it warning, which the trade rules refuse by default; `notes` (an input no analyst depends on, or no
news, which is a normal state) are shown but leave the status unchanged.
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.data import instruments, queries
from app.data.market_hours import is_open
from app.data.timeframes import TIMEFRAMES
from app.data.types import ValidationStatus
from app.models import MarketSnapshotRow

REQUIRED_TFS = ("M15", "H1", "H4", "D1")
# Not read by any analyst (app/agents/analyst.py TIMEFRAMES): a stale series here is noted but does not lower
# the snapshot's status, so it cannot block a trade. M5 still feeds the paper account's fills and exits.
UNREAD_TFS = ("M5", "M30")
QUOTE_MAX_AGE = timedelta(seconds=90)  # OANDA, polled every 15 s
TWELVEDATA_QUOTE_MAX_AGE = timedelta(seconds=420)  # Twelve Data, polled every 5 min (credit budget)


def quote_max_age(symbol: str | None = None) -> timedelta:
    s = get_settings()
    if s.quote_max_age_seconds > 0:
        return timedelta(seconds=s.quote_max_age_seconds)
    return TWELVEDATA_QUOTE_MAX_AGE if queries.primary_provider(symbol) == "twelvedata" else QUOTE_MAX_AGE


def build(db: Session, symbol: str) -> MarketSnapshotRow:
    inst = instruments.get(symbol)
    now = datetime.now(UTC)
    market_open = is_open(inst.asset_class, now)
    quality: dict = {"market_open": market_open, "inputs": {}, "blocking": [], "warnings": [], "notes": []}
    payload: dict = {
        "instrument": symbol,
        "as_of": now.isoformat(),
        "market_data_provider": queries.primary_provider(symbol),
        "timeframes": {},
    }

    for tf in TIMEFRAMES:
        data = queries.candles(db, symbol, tf, limit=300)
        fr, val = data["freshness"], data["validation"]
        quality["inputs"][f"candles_{tf}"] = {
            "freshness": fr,
            "validation": val["status"],
            "issues": val["issues"][:10],
            "bars": len(data["candles"]),
        }
        last = data["candles"][-1] if data["candles"] else None
        payload["timeframes"][tf] = {
            "bars": len(data["candles"]),
            "last": last,
            "first_ts": data["candles"][0]["ts"] if data["candles"] else None,
        }
        if tf in REQUIRED_TFS:
            if fr["status"] in ("missing", "stale"):
                quality["blocking"].append(f"candles_{tf}:{fr['status']}")
            if val["status"] == "rejected" and fr["status"] != "missing":
                quality["blocking"].append(f"candles_{tf}:invalid")
        elif fr["status"] in ("missing", "stale"):
            (quality["notes"] if tf in UNREAD_TFS else quality["warnings"]).append(
                f"candles_{tf}:{fr['status']}"
            )

    quote = next((q for q in queries.latest_quotes(db) if q["instrument"] == symbol), None)
    payload["quote"] = quote
    if quote is None:
        quality["blocking"].append("quote:missing")
    elif quote["age_seconds"] > quote_max_age(symbol).total_seconds():
        (quality["blocking"] if market_open else quality["warnings"]).append(
            f"quote:{'stale' if market_open else 'market_closed'}"
        )

    macro = queries.macro_latest(db)
    payload["macro"] = macro
    if not macro:
        quality["warnings"].append("macro:missing")
    payload["upcoming_high_impact_events"] = queries.upcoming_high_impact(db, hours=48)
    payload["recent_news"] = [
        {k: n[k] for k in ("id", "title", "source", "url", "published_at", "topics")}
        for n in queries.news(db, limit=25, min_relevance=1)
    ]
    if not payload["recent_news"]:
        # A quiet news period is normal; the news analyst sees the empty list and says so.
        quality["notes"].append("news:none")

    if quality["blocking"]:
        st = ValidationStatus.REJECTED
    elif quality["warnings"]:
        st = ValidationStatus.WARNING
    else:
        st = ValidationStatus.VALID
    row = MarketSnapshotRow(
        instrument=symbol, payload=payload, data_quality=quality, validation_status=st.value
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row
