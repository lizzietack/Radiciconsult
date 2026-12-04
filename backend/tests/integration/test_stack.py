"""Integration tests against the running Compose stack (run inside the backend container).

docker compose exec backend pytest -m integration
"""

import os

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.db.session import get_engine

pytestmark = pytest.mark.integration
BASE = os.environ.get("BACKEND_URL", "http://localhost:8000")
KEY = os.environ.get("API_KEY", "")


def test_ready_reports_db_and_redis():
    r = httpx.get(f"{BASE}/health/ready", timeout=10)
    assert r.status_code == 200, r.text
    checks = r.json()["checks"]
    assert checks["database"]["ok"] and checks["redis"]["ok"]
    assert checks["database"]["migration"] == "0010"


def test_timescaledb_enabled():
    with get_engine().connect() as c:
        assert c.execute(text("select extversion from pg_extension where extname='timescaledb'")).scalar()


def test_system_events_append_only():
    with get_engine().begin() as c:
        c.execute(
            text(
                "insert into system_events(id, level, source, event_type, message) "
                "values (gen_random_uuid(), 'INFO', 'test', 'test', 'immutability check')"
            )
        )
    with pytest.raises(DBAPIError, match="append-only"), get_engine().begin() as c:
        c.execute(text("update system_events set message='tampered' where source='test'"))
    with pytest.raises(DBAPIError, match="append-only"), get_engine().begin() as c:
        c.execute(text("delete from system_events where source='test'"))


def test_all_worker_queues_have_consumers():
    r = httpx.get(f"{BASE}/api/v1/system/workers", headers={"X-API-Key": KEY}, timeout=15)
    assert r.status_code == 200
    for q, consumers in r.json()["queues"].items():
        if q in ("agents", "market", "news", "paper"):
            assert consumers, f"no consumer for queue {q}"


def test_ollama_endpoint_returns_structured_status():
    r = httpx.get(f"{BASE}/api/v1/system/ollama", headers={"X-API-Key": KEY}, timeout=15)
    assert r.status_code == 200
    body = r.json()
    assert "reachable" in body and body["base_url"]
    if os.environ.get("EXPECT_OLLAMA") == "1":
        assert body["reachable"], body.get("error")


def test_market_api_endpoints_respond():
    h = {"X-API-Key": KEY}
    for path in (
        "/api/v1/market/instruments",
        "/api/v1/market/quotes",
        "/api/v1/market/macro",
        "/api/v1/news?limit=5",
        "/api/v1/calendar",
        "/api/v1/providers",
        "/api/v1/market/candles/XAUUSD?timeframe=H1&limit=10",
    ):
        r = httpx.get(f"{BASE}{path}", headers=h, timeout=15)
        assert r.status_code == 200, (path, r.text)
    assert httpx.get(f"{BASE}/api/v1/market/candles/NOPE", headers=h).status_code == 404
    assert httpx.get(f"{BASE}/api/v1/market/candles/XAUUSD?timeframe=M1", headers=h).status_code == 422


def test_providers_report_not_configured_without_keys():
    r = httpx.get(f"{BASE}/api/v1/providers", headers={"X-API-Key": KEY}, timeout=10).json()
    # The configured market data provider (Twelve Data by default) plus FRED and Finnhub.
    assert set(r) == {"twelvedata", "fred", "finnhub"}
    assert "credits" in r["twelvedata"] and r["twelvedata"]["role"] == "market_data"
    for p in r.values():
        if not p["configured"]:
            assert p["state"] == "not_configured"


def test_judge_endpoints():
    h = {"X-API-Key": KEY}
    r = httpx.get(f"{BASE}/api/v1/judge/XAUUSD/latest", headers=h, timeout=10)
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == {"judge", "verdict"}
    assert body["judge"]["model"] and "configured" in body["judge"]
    assert httpx.get(f"{BASE}/api/v1/judge/NOPE/latest", headers=h).status_code == 404
    assert httpx.get(f"{BASE}/api/v1/judge/XAUUSD/latest").status_code == 401


def test_analysis_and_llm_endpoints():
    h = {"X-API-Key": KEY}
    r = httpx.get(f"{BASE}/api/v1/analysis/XAUUSD/latest", headers=h, timeout=10)
    assert r.status_code == 200, r.text
    team = r.json()["team"]
    assert len(team["roles"]) == 9 and {x["role"] for x in team["roles"]} >= {
        "technical",
        "risk",
        "strategist",
    }
    m = httpx.get(f"{BASE}/api/v1/llm/models", headers=h, timeout=15).json()
    ids = {x["id"]: x for x in m["models"]}
    assert ids["local-default"]["usable"] and not ids["openai-compatible-example"]["usable"]
    # No key field or key value may appear (a message naming an unset variable is fine).
    assert '"api_key"' not in r.text.lower() and KEY not in r.text
    u = httpx.get(f"{BASE}/api/v1/llm/usage?hours=24", headers=h, timeout=10).json()
    assert {"items", "total_cost_usd", "total_calls"} <= set(u)
    assert httpx.get(f"{BASE}/api/v1/analysis/runs/not-a-uuid", headers=h).status_code == 404
    assert httpx.get(f"{BASE}/api/v1/llm/models").status_code == 401


def test_consensus_endpoints():
    h = {"X-API-Key": KEY}
    r = httpx.get(f"{BASE}/api/v1/consensus/XAUUSD/latest", headers=h, timeout=10)
    assert r.status_code == 200, r.text
    assert set(r.json()) == {"consensus", "run"}
    hist = httpx.get(f"{BASE}/api/v1/consensus/XAUUSD/history?limit=5", headers=h, timeout=10)
    assert hist.status_code == 200 and isinstance(hist.json(), list)
    assert httpx.get(f"{BASE}/api/v1/consensus/verify/not-a-uuid", headers=h).status_code == 404
    assert httpx.get(f"{BASE}/api/v1/consensus/NOPE/latest", headers=h).status_code == 404
    assert httpx.get(f"{BASE}/api/v1/consensus/XAUUSD/latest").status_code == 401
