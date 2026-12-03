"""Per-provider health recorded in Redis for the dashboard and for analysis gating."""

import json
from datetime import UTC, datetime

import redis

from app.core.config import get_settings

KEY = "hq:provider:{}"
PROVIDERS = ("oanda", "fred", "finnhub")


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


def all_status() -> dict:
    r = _r()
    s = get_settings()
    configured = {
        "oanda": bool(s.oanda_api_token.get_secret_value()),
        "fred": bool(s.fred_api_key.get_secret_value()),
        "finnhub": bool(s.finnhub_api_key.get_secret_value()),
    }
    out = {}
    for p in PROVIDERS:
        raw = r.get(KEY.format(p))
        st = json.loads(raw) if raw else {"provider": p, "state": "never_run", "jobs": {}}
        st["configured"] = configured[p]
        if not configured[p]:
            st["state"] = "not_configured"
        out[p] = st
    return out
