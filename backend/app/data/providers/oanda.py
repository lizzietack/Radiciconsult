"""OANDA v20 REST adapter — READ-ONLY market data (candles, prices, account discovery for pricing).

This module must never call order, trade or position endpoints (enforced by a test).
Volumes from OANDA are tick volumes, not exchange-traded volume.
"""

from datetime import datetime
from decimal import Decimal, InvalidOperation

import httpx

from app.data import instruments
from app.data.providers.base import (
    ProviderBadResponse,
    ProviderNotConfigured,
    guarded_get,
    json_body,
    utcnow,
)
from app.data.timeframes import TIMEFRAMES
from app.data.types import Candle, Quote

NAME = "oanda"
HOSTS = {"practice": "https://api-fxpractice.oanda.com", "live": "https://api-fxtrade.oanda.com"}
MAX_COUNT = 5000


def parse_time(s: str) -> datetime:
    """OANDA RFC3339 with nanoseconds: 2026-12-03T09:00:00.000000000Z."""
    if not s.endswith("Z"):
        raise ValueError(f"unexpected OANDA timestamp {s!r}")
    head, _, frac = s[:-1].partition(".")
    micro = (frac + "000000")[:6]
    return datetime.fromisoformat(f"{head}.{micro}+00:00")


def _dec(v) -> Decimal:
    try:
        return Decimal(str(v))
    except (InvalidOperation, TypeError) as e:
        raise ProviderBadResponse(NAME, f"non-numeric price {v!r}") from e


class OandaClient:
    def __init__(
        self,
        token: str,
        environment: str = "practice",
        account_id: str = "",
        timeout: float = 15.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        if not token:
            raise ProviderNotConfigured(NAME, "OANDA_API_TOKEN is not set")
        self._account_id = account_id
        self._client = httpx.AsyncClient(
            base_url=HOSTS[environment],
            timeout=timeout,
            transport=transport,
            headers={"Authorization": f"Bearer {token}", "Accept-Datetime-Format": "RFC3339"},
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def account_id(self) -> str:
        if not self._account_id:
            body = json_body(await guarded_get(self._client, NAME, "/v3/accounts"), NAME)
            accounts = body.get("accounts") or []
            if not accounts:
                raise ProviderBadResponse(NAME, "token has no accounts; set OANDA_ACCOUNT_ID")
            self._account_id = accounts[0]["id"]
        return self._account_id

    async def candles(
        self, instrument: str, timeframe: str, *, count: int = 500, start: datetime | None = None
    ) -> list[Candle]:
        psym = instruments.provider_symbol(instrument, NAME)
        gran = TIMEFRAMES[timeframe][1]
        params: dict = {
            "granularity": gran,
            "price": "MBA",
            "alignmentTimezone": "UTC",
            "dailyAlignment": 0,
            "weeklyAlignment": "Monday",
        }
        if start is not None:
            params["from"] = start.strftime("%Y-%m-%dT%H:%M:%S.000000000Z")
            params["count"] = min(count, MAX_COUNT)
        else:
            params["count"] = min(count, MAX_COUNT)
        resp = await guarded_get(self._client, NAME, f"/v3/instruments/{psym}/candles", params=params)
        retrieved = utcnow()
        body = json_body(resp, NAME)
        if body.get("instrument") != psym:
            raise ProviderBadResponse(
                NAME, f"instrument mismatch: asked {psym}, got {body.get('instrument')}"
            )
        if body.get("granularity") != gran:
            raise ProviderBadResponse(
                NAME, f"granularity mismatch: asked {gran}, got {body.get('granularity')}"
            )
        out: list[Candle] = []
        for c in body.get("candles", []):
            mid = c.get("mid")
            if not mid:
                raise ProviderBadResponse(NAME, "candle without mid prices")
            out.append(
                Candle(
                    instrument=instrument,
                    timeframe=timeframe,
                    ts=parse_time(c["time"]),
                    open=_dec(mid["o"]),
                    high=_dec(mid["h"]),
                    low=_dec(mid["l"]),
                    close=_dec(mid["c"]),
                    volume=int(c["volume"]) if c.get("volume") is not None else None,
                    complete=bool(c.get("complete")),
                    provider=NAME,
                    retrieved_at=retrieved,
                    bid_close=_dec(c["bid"]["c"]) if c.get("bid") else None,
                    ask_close=_dec(c["ask"]["c"]) if c.get("ask") else None,
                )
            )
        return out

    async def quotes(self, symbols: list[str]) -> list[Quote]:
        psyms = [instruments.provider_symbol(s, NAME) for s in symbols]
        acct = await self.account_id()
        resp = await guarded_get(
            self._client, NAME, f"/v3/accounts/{acct}/pricing", params={"instruments": ",".join(psyms)}
        )
        retrieved = utcnow()
        out: list[Quote] = []
        for p in json_body(resp, NAME).get("prices", []):
            sym = instruments.from_provider_symbol(NAME, p.get("instrument", ""))
            if sym is None or sym not in symbols:
                raise ProviderBadResponse(NAME, f"unexpected instrument in pricing: {p.get('instrument')}")
            bids, asks = p.get("bids") or [], p.get("asks") or []
            if not bids or not asks:
                continue  # no executable price (e.g. market closed); not fabricated
            out.append(
                Quote(
                    instrument=sym,
                    ts=parse_time(p["time"]),
                    bid=_dec(bids[0]["price"]),
                    ask=_dec(asks[0]["price"]),
                    tradeable=bool(p.get("tradeable")),
                    provider=NAME,
                    retrieved_at=retrieved,
                )
            )
        return out
