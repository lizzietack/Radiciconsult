"""Which data problems block a trade, and the refresh before an analysis run (real Postgres; provider calls
are replaced by a fake that stores fresh bars, so this tests our logic, not the provider)."""

from contextlib import contextmanager
from datetime import timedelta

import pytest

from app.data import snapshot, sync
from app.workers import agent_tasks
from tests.integration.test_market_data import _seed_fresh, db, oanda_primary  # noqa: F401

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def _provider(oanda_primary):  # noqa: F811
    yield


def test_unread_timeframes_and_no_news_are_notes_not_warnings(db, monkeypatch):  # noqa: F811
    _seed_fresh(db)
    monkeypatch.setattr(snapshot, "TIMEFRAMES", ["M5", "M15", "H1", "H4", "D1"])
    real = snapshot.queries.candles

    def candles(db_, sym, tf, limit=300, provider=None):
        out = real(db_, sym, tf, limit, provider)
        if tf == "M5":
            out["freshness"] = {"status": "stale", "latest": None}
        return out

    monkeypatch.setattr(snapshot.queries, "candles", candles)
    q = snapshot.build(db, "BTCUSD").data_quality
    assert "candles_M5:stale" in q["notes"]
    assert "candles_M5:stale" not in q["warnings"] and "candles_M5:stale" not in q["blocking"]
    assert "news:none" in q["notes"] and "news:none" not in q["warnings"]  # the seed stores no news


def test_refresh_before_run_fetches_stale_inputs(db, monkeypatch):  # noqa: F811
    _seed_fresh(db, stale_by=timedelta(hours=6))
    called = {}

    async def fake_candles(tfs, symbols=None, **_):
        called["candles"] = (tfs, symbols)
        _seed_fresh(db)
        return {"ok": True}

    async def fake_quotes(*_, **__):
        called["quotes"] = True
        return {"ok": True}

    monkeypatch.setattr(sync, "sync_candles", fake_candles)
    monkeypatch.setattr(sync, "sync_quotes", fake_quotes)

    @contextmanager
    def scope():
        yield db

    assert agent_tasks._stale_inputs("BTCUSD", scope)  # stale before
    assert agent_tasks.refresh_before_run("BTCUSD", scope) == []
    # Only what is stale is fetched: after 6 h that is M15 and H1, as in the real 06:44 run, and H4 too when
    # the clock is past the point where its next bar was due; D1 allows longer.
    tfs, symbols = called["candles"]
    assert symbols == ["BTCUSD"] and called["quotes"]
    assert tfs[:2] == ["M15", "H1"] and set(tfs) <= {"M15", "H1", "H4"}


def test_refresh_reports_what_is_still_stale(db, monkeypatch):  # noqa: F811
    _seed_fresh(db, stale_by=timedelta(hours=6))

    async def failing(*_, **__):
        raise RuntimeError("provider down")

    monkeypatch.setattr(sync, "sync_candles", failing)
    monkeypatch.setattr(sync, "sync_quotes", failing)

    @contextmanager
    def scope():
        yield db

    still = agent_tasks.refresh_before_run("BTCUSD", scope)
    assert "candles_H1:stale" in still and "quote" in still


def test_nothing_fetched_when_fresh(db, monkeypatch):  # noqa: F811
    _seed_fresh(db)

    async def boom(*_, **__):
        raise AssertionError("must not fetch")

    monkeypatch.setattr(sync, "sync_candles", boom)
    monkeypatch.setattr(sync, "sync_quotes", boom)

    @contextmanager
    def scope():
        yield db

    assert agent_tasks.refresh_before_run("BTCUSD", scope) == []
