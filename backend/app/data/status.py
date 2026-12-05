"""Per-provider health recorded in Redis for the dashboard and for analysis gating."""

import json
from datetime import UTC, datetime

import redis

from app.core.config import get_settings

KEY = "hq:provider:{}"
PROVIDERS = ("twelvedata", "oanda", "mt5", "binance", "fred", "finnhub")
MARKET_PROVIDERS = ("twelvedata", "oanda", "mt5", "binance")


def active_providers() -> list[str]:
    """The configured market data provider plus the macro/news providers."""
    return [get_settings().market_data_provider, "fred", "finnhub"]


def _r() -> redis.Redis:
    return redis.Redis.from_url(get_settings().redis_url, socket_timeout=3)


def record(
    provider: str, job: str, state: str, detail: str | None = None, records: int | None = None
) -> None:
    r = _r()
    key = KEY.format(provider)
    cur = json.loads(r.get(key) or "{}")
    now = datetime.now(UTC).isoformat()
    jobs = cur.get("jobs", {})
    jobs[job] = {"state": state, "at": now, "detail": detail, "records": records}
    if state == "ok":
        jobs[job]["last_success"] = now
    elif job in cur.get("jobs", {}):
        jobs[job]["last_success"] = cur["jobs"][job].get("last_success")
    overall = "ok" if all(j["state"] == "ok" for j in jobs.values()) else state
    if any(j["state"] == "ok" for j in jobs.values()) and overall != "ok":
        overall = "degraded"
    r.set(key, json.dumps({"provider": provider, "state": overall, "jobs": jobs, "updated_at": now}))


def configured_map() -> dict[str, bool]:
    """Whether each provider has what it needs (a key or token). No network calls."""
    s = get_settings()
    return {
        "twelvedata": bool(s.twelvedata_api_key.get_secret_value()),
        "oanda": bool(s.oanda_api_token.get_secret_value()),
        "fred": bool(s.fred_api_key.get_secret_value()),
        "finnhub": bool(s.finnhub_api_key.get_secret_value()),
        "mt5": bool(s.mt5_bridge_token.get_secret_value()),
        "binance": True,  # public data, no key
    }


def all_status(extra: list[str] | None = None) -> dict:
    """extra: further market providers in use (MT5 or Binance, when a market that uses them is on)."""
    r = _r()
    s = get_settings()
    configured = configured_map()
    out = {}
    for p in dict.fromkeys(active_providers() + (extra or [])):
        raw = r.get(KEY.format(p))
        st = json.loads(raw) if raw else {"provider": p, "state": "never_run", "jobs": {}}
        st["configured"] = configured[p]
        if not configured[p]:
            st["state"] = "not_configured"
        if p in MARKET_PROVIDERS:
            st["role"] = "market_data"
        if p == "twelvedata":
            from app.data.credits import CreditBudget

            st["credits"] = CreditBudget(
                p, s.twelvedata_credits_per_minute, s.twelvedata_credits_per_day, r
            ).usage()
        out[p] = st
    return out
