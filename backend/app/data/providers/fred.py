"""FRED (Federal Reserve Bank of St. Louis) adapter: macro series and release calendar dates.

FRED authenticates with an `api_key` query parameter only.
"""

from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

import httpx

from app.data.macro_series import FRED_RELEASES, RELEASE_TIME_ET
from app.data.providers.base import ProviderBadResponse, ProviderNotConfigured, guarded_get, json_body, utcnow
from app.data.types import EconomicEventRecord, MacroObservation

NAME = "fred"
NEW_YORK = ZoneInfo("America/New_York")
BASE = "https://api.stlouisfed.org"


class FredClient:
    def __init__(
        self, api_key: str, timeout: float = 15.0, transport: httpx.AsyncBaseTransport | None = None
    ):
        if not api_key:
            raise ProviderNotConfigured(NAME, "FRED_API_KEY is not set")
        self._key = api_key
        self._client = httpx.AsyncClient(base_url=BASE, timeout=timeout, transport=transport)

    async def aclose(self) -> None:
        await self._client.aclose()

    def _p(self, **kw) -> dict:
        return {"api_key": self._key, "file_type": "json", **kw}

    async def observations(self, series_id: str, start: date | None = None) -> list[MacroObservation]:
        params = self._p(series_id=series_id, sort_order="asc")
        if start:
            params["observation_start"] = start.isoformat()
        resp = await guarded_get(self._client, NAME, "/fred/series/observations", params=params)
        retrieved = utcnow()
        body = json_body(resp, NAME)
        if "observations" not in body:
            raise ProviderBadResponse(NAME, "missing 'observations'")
        out = []
        for o in body["observations"]:
            raw = o.get("value")
            try:
                val = None if raw in (".", "", None) else Decimal(raw)
            except InvalidOperation as e:
                raise ProviderBadResponse(NAME, f"bad value {raw!r} for {series_id}") from e
            out.append(
                MacroObservation(
                    series_id=series_id,
                    obs_date=date.fromisoformat(o["date"]),
                    value=val,
                    provider=NAME,
                    retrieved_at=retrieved,
                    realtime_start=date.fromisoformat(o["realtime_start"])
                    if o.get("realtime_start")
                    else None,
                )
            )
        return out

    async def release_calendar(self, start: date) -> list[EconomicEventRecord]:
        """Scheduled US data releases. FRED gives only the date; the event is placed at the standard 08:30 New York
        release time and marked time_known=False (the time is the published schedule, not confirmed per release)."""
        retrieved = utcnow()
        out: list[EconomicEventRecord] = []
        for rid, meta in FRED_RELEASES.items():
            params = self._p(
                release_id=rid,
                realtime_start=start.isoformat(),
                realtime_end="9999-12-31",
                include_release_dates_with_no_data="true",
                sort_order="asc",
                limit=50,
            )
            resp = await guarded_get(self._client, NAME, "/fred/release/dates", params=params)
            for d in json_body(resp, NAME).get("release_dates", []):
                day = date.fromisoformat(d["date"])
                if day < start:
                    continue
                out.append(
                    EconomicEventRecord(
                        provider=NAME,
                        country="US",
                        event=meta["event"],
                        # Standard 08:30 New York release time (handles daylight saving), stored in UTC.
                        scheduled_at=datetime(
                            day.year, day.month, day.day, *RELEASE_TIME_ET, tzinfo=NEW_YORK
                        ).astimezone(UTC),
                        time_known=False,
                        importance=meta["importance"],
                        actual=None,
                        forecast=None,
                        previous=None,
                        unit=None,
                        retrieved_at=retrieved,
                        source_url=f"https://fred.stlouisfed.org/releases/calendar?rid={rid}",
                    )
                )
        return out
