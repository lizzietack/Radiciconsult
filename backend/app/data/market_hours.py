"""Trading-session model for spot FX and metals (OTC, quoted ~24/5).

Approximation (documented limitation): weekly close Friday 17:00 New York, reopen Sunday 17:00 NY
(metals 18:00 NY). Metals also pause daily 17:00-18:00 NY. Exchange/bank holidays are NOT modelled;
a holiday shows as a gap flagged "unexpected" rather than silently ignored.
"""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")


def is_open(asset_class: str, t: datetime) -> bool:
    if asset_class == "crypto":
        return True
    ny = t.astimezone(NY)
    wd, hour = ny.weekday(), ny.hour  # Mon=0 .. Sun=6
    reopen_hour = 18 if asset_class == "metal" else 17
    if wd == 5:  # Saturday
        return False
    if wd == 4 and hour >= 17:  # Friday after close
        return False
    if wd == 6 and hour < reopen_hour:  # Sunday before open
        return False
    return not (asset_class == "metal" and hour == 17)  # daily maintenance break


def bar_overlaps_open(asset_class: str, start: datetime, length: timedelta) -> bool:
    """True if the market is open at any 5-minute point within [start, start+length)."""
    step = timedelta(minutes=5)
    t = start
    end = start + length
    while t < end:
        if is_open(asset_class, t):
            return True
        t += step
    return False
