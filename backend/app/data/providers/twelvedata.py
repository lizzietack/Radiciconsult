"""Twelve Data REST adapter: READ-ONLY market data (time series and latest price).

Notes on what this data is, so nothing downstream over-claims:
- Forex and metals prices are aggregated OTC quotes. There is no exchange volume, so `volume` is None.
- `/quote` gives a single last price, not bid/ask. Quotes are stored with quote_type="last" and
  bid == ask; the spread is unknown and must be shown as unavailable.
- Twelve Data can return HTTP 200 with {"status": "error", "code": ...}, so the body is always checked.
- The API key is sent in the Authorization header, never in the URL, so it does not appear in logs.
- Every symbol in a request costs 1 API credit. Pass a `spend` callable to enforce a local budget.
"""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation

import httpx

from app.data import instruments
from app.data.providers.base import (
    ProviderAccessDenied,
    ProviderAuthError,
    ProviderBadResponse,
    ProviderNotConfigured,
    ProviderRateLimited,
    ProviderUnavailable,
    guarded_get,
    json_body,
    utcnow,
)
from app.data.timeframes import duration
from app.data.types import Candle, Quote

NAME = "twelvedata"
BASE_URL = "https://api.twelvedata.com"
MAX_OUTPUTSIZE = 5000

# Internal timeframe -> Twelve Data interval
INTERVALS: dict[str, str] = {
    "M5": "5min",
    "M15": "15min",
    "M30": "30min",
    "H1": "1h",
    "H4": "4h",
    "D1": "1day",
    "W1": "1week",
}


def check_body(body) -> None:
    """Raise the typed error for a Twelve Data error body (which may arrive with HTTP 200)."""
    if not isinstance(body, dict) or body.get("status") != "error":
        return
    code = body.get("code")
    msg = str(body.get("message", "error"))[:200]
    if code == 401:
        raise ProviderAuthError(NAME, msg, 401)
    if code == 403:
        raise ProviderAccessDenied(NAME, msg, 403)
    if code == 429:
        raise ProviderRateLimited(NAME, msg, 429)
    if isinstance(code, int) and code >= 500:
        raise ProviderUnavailable(NAME, f"code {code}: {msg}", code)
    raise ProviderBadResponse(NAME, f"code {code}: {msg}", code if isinstance(code, int) else None)


def parse_datetime(s: str) -> datetime:
    """'YYYY-MM-DD HH:MM:SS' or 'YYYY-MM-DD', requested with timezone=UTC."""
    try:
        if len(s) == 10:
            return datetime.fromisoformat(s).replace(tzinfo=UTC)
        return datetime.strptime(s, "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)
    except ValueError as e:
        raise ProviderBadResponse(NAME, f"unexpected datetime {s!r}") from e


def bar_open(ts: datetime, timeframe: str) -> datetime:
    """Normalise labels to our convention: weekly bars open Monday 00:00 UTC.
    A weekly label on Sunday (FX week opens Sunday evening) belongs to the week starting the next day."""
    if timeframe != "W1":
        return ts
    day = ts.replace(hour=0, minute=0, second=0, microsecond=0)
    if day.weekday() == 6:
        return day + timedelta(days=1)
    return day - timedelta(days=day.weekday())


def _dec(v) -> Decimal:
    try:
        d = Decimal(str(v))
    except (InvalidOperation, TypeError) as e:
        raise ProviderBadResponse(NAME, f"non-numeric price {v!r}") from e
    if not d.is_finite():
        raise ProviderBadResponse(NAME, f"non-finite price {v!r}")
    return d


class TwelveDataClient:
    def __init__(
        self,
        api_key: str,
        timeout: float = 15.0,
        transport: httpx.AsyncBaseTransport | None = None,
        spend: Callable[[int], None] | None = None,
    ):
        if not api_key:
            raise ProviderNotConfigured(NAME, "TWELVEDATA_API_KEY is not set")
        self._spend = spend or (lambda n: None)
        self._client = httpx.AsyncClient(
            base_url=BASE_URL,
            timeout=timeout,
            transport=transport,
            headers={"Authorization": f"apikey {api_key}"},
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _get(self, path: str, params: dict, credits: int):
        self._spend(credits)
        body = json_body(await guarded_get(self._client, NAME, path, params=params), NAME)
        check_body(body)
        return body

    async def candles(
        self, instrument: str, timeframe: str, *, count: int = 500, start: datetime | None = None
    ) -> list[Candle]:
        psym = instruments.provider_symbol(instrument, NAME)
        interval = INTERVALS[timeframe]
        params: dict = {
            "symbol": psym,
            "interval": interval,
            "timezone": "UTC",
            "order": "asc",
            "outputsize": min(count, MAX_OUTPUTSIZE),
        }
        if start is not None:
            params["start_date"] = start.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S")
        body = await self._get("/time_series", params, credits=1)
        retrieved = utcnow()
        meta = body.get("meta") or {}
        if meta.get("symbol") != psym:
            raise ProviderBadResponse(NAME, f"symbol mismatch: asked {psym}, got {meta.get('symbol')}")
        if meta.get("interval") != interval:
            raise ProviderBadResponse(
                NAME, f"interval mismatch: asked {interval}, got {meta.get('interval')}"
            )
        values = body.get("values")
        if not isinstance(values, list):
            raise ProviderBadResponse(NAME, "time_series without values")
        tf_len = duration(timeframe)
        out: list[Candle] = []
        for v in values:
            ts = bar_open(parse_datetime(v["datetime"]), timeframe)
            out.append(
                Candle(
                    instrument=instrument,
                    timeframe=timeframe,
                    ts=ts,
                    open=_dec(v["open"]),
                    high=_dec(v["high"]),
                    low=_dec(v["low"]),
                    close=_dec(v["close"]),
                    volume=None,
                    # Twelve Data includes the bar still forming; it is complete once its period ended.
                    complete=ts + tf_len <= retrieved,
                    provider=NAME,
                    retrieved_at=retrieved,
                )
            )
        out.sort(key=lambda c: c.ts)
        return out

    async def quotes(self, symbols: list[str]) -> list[Quote]:
        if not symbols:
            return []
        psyms = {instruments.provider_symbol(s, NAME): s for s in symbols}
        body = await self._get(
            "/quote", {"symbol": ",".join(psyms), "interval": "1min", "timezone": "UTC"}, len(psyms)
        )
        retrieved = utcnow()
        # One symbol -> a flat object; several -> {"XAU/USD": {...}, ...}
        items = {body.get("symbol"): body} if "symbol" in body else body
        out: list[Quote] = []
        for psym, q in items.items():
            if psym not in psyms:
                raise ProviderBadResponse(NAME, f"unexpected symbol in quote: {psym}")
            check_body(q)
            if q.get("symbol") != psym:
                raise ProviderBadResponse(NAME, f"symbol mismatch: asked {psym}, got {q.get('symbol')}")
            if q.get("close") is None:
                continue  # no price available; nothing is fabricated
            stamp = q.get("last_quote_at") or q.get("timestamp")
            if stamp is None:
                raise ProviderBadResponse(NAME, f"quote for {psym} has no timestamp")
            price = _dec(q["close"])
            out.append(
                Quote(
                    instrument=psyms[psym],
                    ts=datetime.fromtimestamp(int(stamp), UTC),
                    bid=price,
                    ask=price,
                    tradeable=bool(q.get("is_market_open")),
                    provider=NAME,
                    retrieved_at=retrieved,
                    quote_type="last",
                )
            )
        return out
