from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.main import create_app

KEY = "test-key-0123456789abcdef-xyz"


def _client(api_key: str = KEY) -> TestClient:
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: Settings(api_key=api_key)
    return TestClient(app)


def test_live_probe_is_public():
    assert _client().get("/health/live").json() == {"status": "ok"}


def test_missing_key_rejected():
    assert _client().get("/api/v1/system/info").status_code == 401


def test_wrong_key_rejected():
    r = _client().get("/api/v1/system/info", headers={"X-API-Key": "nope" * 8})
    assert r.status_code == 401


def test_unconfigured_key_fails_closed():
    r = _client(api_key="").get("/api/v1/system/info", headers={"X-API-Key": "anything"})
    assert r.status_code == 503


def test_info_reports_paper_mode():
    r = _client().get("/api/v1/system/info", headers={"X-API-Key": KEY})
    assert r.status_code == 200
    body = r.json()
    assert body["trading_mode"] == "paper"
    assert body["broker_execution"] == "not available in this release"
