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
    assert checks["database"]["migration"] == "0001"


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
