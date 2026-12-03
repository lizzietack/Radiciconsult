from datetime import timedelta

# Internal timeframe -> (duration, OANDA granularity)
TIMEFRAMES: dict[str, tuple[timedelta, str]] = {
    "M5": (timedelta(minutes=5), "M5"),
    "M15": (timedelta(minutes=15), "M15"),
    "M30": (timedelta(minutes=30), "M30"),
    "H1": (timedelta(hours=1), "H1"),
    "H4": (timedelta(hours=4), "H4"),
    "D1": (timedelta(days=1), "D"),
    "W1": (timedelta(weeks=1), "W"),
}


def duration(tf: str) -> timedelta:
    try:
        return TIMEFRAMES[tf][0]
    except KeyError as e:
        raise ValueError(f"unsupported timeframe {tf!r}; expected one of {list(TIMEFRAMES)}") from e
