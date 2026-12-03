"""Pipeline WIRING test: sync job -> adapter -> validation -> Postgres -> query layer.

Provider HTTP responses here are simulated, so this verifies our plumbing only. It is NOT evidence of a
live provider integration (that is tests/live). DB writes are rolled back and provider-status writes are
captured in memory, so the real dashboard never shows a simulated success.
"""

from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy.orm import Session

from app.data import queries, sync
from app.data.providers import oanda as oanda_mod
from app.db.session import get_engine

pytestmark = pytest.mark.integration


@pytest.fixture
def env(monkeypatch):
    conn = get_engine().connect()
    trans = conn.begin()
    db = Session(bind=conn, join_transaction_mode="create_savepoint")

    @contextmanager
    def scope():
        yield db

    recorded = []
    monkeypatch.setattr(sync, "session_scope", scope)
    monkeypatch.setattr(sync.status, "record", lambda *a, **k: recorded.append((a, k)))
    yield db, recorded
    db.close()
    trans.rollback()
    conn.close()


def _fake_oanda(handler, monkeypatch):
    real = oanda_mod.OandaClient

    def factory():
        return real("simulated-token", transport=httpx.MockTransport(handler))

    monkeypatch.setattr(sync, "_oanda", factory)


def _candles_handler(req: httpx.Request) -> httpx.Response:
    end = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    bars = []
    for i in range(48, 0, -1):
        t = end - timedelta(hours=i)
        bars.append(
            {
                "complete": True,
                "volume": 100,
                "time": t.strftime("%Y-%m-%dT%H:%M:%S.000000000Z"),
                "mid": {"o": "2650.0", "h": "2652.0", "l": "2649.0", "c": "2651.0"},
            }
        )
    return httpx.Response(200, json={"instrument": "XAU_USD", "granularity": "H1", "candles": bars})


async def test_candle_sync_stores_and_serves(env, monkeypatch):
    db, recorded = env
    _fake_oanda(_candles_handler, monkeypatch)
    res = await sync.sync_candles(["H1"], ["XAUUSD"])
    assert res["ok"], res
    assert res["results"]["XAUUSD:H1"]["stored"] == 48
    served = queries.candles(db, "XAUUSD", "H1", limit=1000)
    assert len(served["candles"]) >= 48
    assert recorded[-1][0][:3] == ("oanda", "candles:H1", "ok")


async def test_provider_outage_recorded_not_converted_to_data(env, monkeypatch):
    db, recorded = env
    before = len(queries.candles(db, "XAUUSD", "H1", limit=5000)["candles"])
    _fake_oanda(lambda r: httpx.Response(503, json={"errorMessage": "down"}), monkeypatch)
    res = await sync.sync_candles(["H1"], ["XAUUSD"])
    assert len(queries.candles(db, "XAUUSD", "H1", limit=5000)["candles"]) == before
    assert res == {
        "ok": False,
        "provider": "oanda",
        "job": "candles:H1",
        "error": "unavailable",
        "detail": "HTTP 503: down",
    }
    assert recorded[-1][0][2] == "unavailable"


async def test_missing_credentials_reported(env):
    _, recorded = env
    res = await sync.sync_news()
    assert res["ok"] is False and res["error"] == "not_configured"
    assert recorded[-1][0][:3] == ("finnhub", "news", "not_configured")
