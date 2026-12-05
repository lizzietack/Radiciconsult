"""Which markets are switched on. Gold is always on; the others are chosen on the Markets page.

Stored in app_settings under "markets.enabled". A switched-on market gets its prices synced every few
minutes from its own source (MT5 for forex, Binance for crypto), and its paper position, prediction checks
and alerts are run like gold's. Analysis runs for it only on request (gold keeps its schedule).
"""

from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.data import instruments
from app.models import AppSetting

KEY = "markets.enabled"
ALWAYS = "XAUUSD"


def _stored(db: Session) -> dict:
    row = db.get(AppSetting, KEY)
    return dict(row.value) if row and isinstance(row.value, dict) else {}


def enabled(db: Session) -> list[str]:
    """Gold first, then the switched-on markets in catalogue order."""
    on = set(_stored(db).get("symbols") or [])
    return [ALWAYS] + [s for s in instruments.SELECTABLE if s in on]


def extra(db: Session) -> list[str]:
    """The switched-on markets besides gold."""
    return enabled(db)[1:]


def set_enabled(db: Session, symbol: str, on: bool) -> list[str]:
    sym = instruments.get(symbol).symbol
    if sym == ALWAYS:
        raise ValueError("gold is always on")
    if sym not in instruments.SELECTABLE:
        raise ValueError(f"{sym} cannot be switched on here")
    cur = set(_stored(db).get("symbols") or [])
    cur = cur | {sym} if on else cur - {sym}
    value = {
        "symbols": [s for s in instruments.SELECTABLE if s in cur],
        "changed_at": datetime.now(UTC).isoformat(),
    }
    row = db.get(AppSetting, KEY)
    if row is None:
        db.add(AppSetting(key=KEY, value=value))
    else:
        row.value = value
    db.commit()
    return enabled(db)


def providers_in_use(db: Session) -> list[str]:
    from app.data.queries import primary_provider

    return list(dict.fromkeys(primary_provider(s) for s in extra(db)))
