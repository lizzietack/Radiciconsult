"""Finnhub adapter: market news and economic calendar.

Finnhub's economic calendar may require a paid plan; a 403 is surfaced as `access_denied`
and the system falls back to the FRED release-date calendar.
"""

import html
import re
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation

import httpx

from app.data.providers.base import ProviderBadResponse, ProviderNotConfigured, guarded_get, json_body, utcnow
from app.data.types import EconomicEventRecord, NewsRecord

NAME = "finnhub"
BASE = "https://finnhub.io/api/v1"
_TAGS = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")
MAX_TITLE, MAX_SUMMARY = 500, 4000


def clean_text(s: str | None, limit: int) -> str:
    """News text is untrusted: strip markup and control characters and cap the length."""
    s = html.unescape(_TAGS.sub(" ", s or ""))
    s = "".join(ch for ch in s if ch.isprintable() or ch in " \n")
    return _WS.sub(" ", s).strip()[:limit]


def _num(v) -> Decimal | None:
    if v is None or v == "":
        return None
    try:
        return Decimal(str(v))
    except InvalidOperation:
        return None


class FinnhubClient:
    def __init__(
        self, api_key: str, timeout: float = 15.0, transport: httpx.AsyncBaseTransport | None = None
    ):
        if not api_key:
            raise ProviderNotConfigured(NAME, "FINNHUB_API_KEY is not set")
        self._client = httpx.AsyncClient(
            base_url=BASE, timeout=timeout, transport=transport, headers={"X-Finnhub-Token": api_key}
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def news(self, category: str = "general") -> list[NewsRecord]:
        resp = await guarded_get(self._client, NAME, "/news", params={"category": category})
        retrieved = utcnow()
        body = json_body(resp, NAME)
        if not isinstance(body, list):
            raise ProviderBadResponse(NAME, "news response is not a list")
        out = []
        for n in body:
            url, ts = n.get("url"), n.get("datetime")
            title = clean_text(n.get("headline"), MAX_TITLE)
            if not url or not ts or not title:
                continue  # unverifiable item: no source link or no timestamp
            out.append(
                NewsRecord(
                    provider=NAME,
                    provider_id=str(n["id"]) if n.get("id") is not None else None,
                    source=clean_text(n.get("source"), 100) or "unknown",
                    url=url[:2000],
                    title=title,
                    summary=clean_text(n.get("summary"), MAX_SUMMARY),
                    category=n.get("category") or category,
                    published_at=datetime.fromtimestamp(int(ts), UTC),
                    retrieved_at=retrieved,
                    related=[r for r in (n.get("related") or "").split(",") if r],
                )
            )
        return out

    async def economic_calendar(self, start: date, end: date) -> list[EconomicEventRecord]:
        resp = await guarded_get(
            self._client,
            NAME,
            "/calendar/economic",
            params={"from": start.isoformat(), "to": end.isoformat()},
        )
        retrieved = utcnow()
        body = json_body(resp, NAME)
        items = body.get("economicCalendar") if isinstance(body, dict) else None
        if items is None:
            raise ProviderBadResponse(NAME, "missing 'economicCalendar'")
        out = []
        for e in items:
            if not e.get("time") or not e.get("event"):
                continue
            # Finnhub calendar times are UTC "YYYY-MM-DD HH:MM:SS"
            when = datetime.fromisoformat(e["time"]).replace(tzinfo=UTC)
            impact = (e.get("impact") or "unknown").lower()
            out.append(
                EconomicEventRecord(
                    provider=NAME,
                    country=(e.get("country") or "").upper()[:8],
                    event=clean_text(e["event"], 300),
                    scheduled_at=when,
                    time_known=True,
                    importance=impact if impact in ("low", "medium", "high") else "unknown",
                    actual=_num(e.get("actual")),
                    forecast=_num(e.get("estimate")),
                    previous=_num(e.get("prev")),
                    unit=e.get("unit") or None,
                    retrieved_at=retrieved,
                )
            )
        return out
