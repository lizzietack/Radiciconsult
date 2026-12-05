"""Stall alerts and the alert-scan lock, against real Postgres and Redis. Prices and heartbeats are
SIMULATED; this shows the rules, not that a real feed was watched."""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest

from app.alerts import detect, rules
from app.core.config import get_settings
from app.data import markets, status
from app.models import AppSetting, QuoteRow
from app.workers import alert_tasks
from tests.integration.test_market_data import db  # noqa: F401

pytestmark = [pytest.mark.integration, pytest.mark.class_providers]
NOW = datetime(2019, 3, 5, 12, 0, tzinfo=UTC)  # a Tuesday: forex open
CFG = {"max_quote_age_minutes": 20, "max_worker_silence_minutes": 10}


@pytest.fixture(autouse=True)
def setup(monkeypatch, db):  # noqa: F811
    key = f"markets.test-{uuid.uuid4().hex[:8]}"
    monkeypatch.setattr(markets, "KEY", key)
    markets.set_enabled(db, "EURUSD", True)
    monkeypatch.setattr(get_settings(), "data_sync_enabled", True)
    monkeypatch.setattr(status, "configured_map", lambda: {"mt5": True})  # gold's provider counts as unset
    monkeypatch.setattr(detect, "_heartbeats", dict)
    yield
    db.delete(db.get(AppSetting, key))
    db.commit()


def quote(db, at):  # noqa: F811
    db.add(
        QuoteRow(
            instrument="EURUSD",
            provider="mt5",
            ts=at,
            bid=D("1.1"),
            ask=D("1.1001"),
            tradeable=True,
            retrieved_at=at,
            validation_status="valid",
            quote_type="bid_ask",
        )
    )
    db.commit()


def test_open_market_with_old_prices_alerts_once_per_stall(db):  # noqa: F811
    quote(db, NOW - timedelta(minutes=5))
    assert detect.data_feed(db, "XAUUSD", NOW, CFG) == []
    quote(db, NOW - timedelta(minutes=45, seconds=1))  # older: irrelevant
    later = NOW + timedelta(minutes=30)
    (c,) = detect.data_feed(db, "XAUUSD", later, CFG)
    assert c.instrument == "EURUSD" and c.severity == "warning"
    assert "35 min ago" in c.title and "bridge" in c.body
    assert c.dedupe_key == f"feed:EURUSD:mt5:{(NOW - timedelta(minutes=5)).isoformat()}"
    # The same stall a minute later has the same key, so it is stored once.
    assert detect.data_feed(db, "XAUUSD", later + timedelta(minutes=1), CFG)[0].dedupe_key == c.dedupe_key


def test_closed_or_just_reopened_market_is_not_a_stall(db):  # noqa: F811
    sat = datetime(2019, 3, 9, 12, 0, tzinfo=UTC)
    assert detect.data_feed(db, "XAUUSD", sat, CFG) == []
    # Sunday 17:10 New York (22:10 UTC in winter): open for only 10 minutes, less than the allowed age.
    assert detect.data_feed(db, "XAUUSD", datetime(2019, 3, 3, 22, 10, tzinfo=UTC), CFG) == []


def test_silent_worker_alerts_but_a_busy_agents_worker_does_not(db, monkeypatch):  # noqa: F811
    quote(db, NOW - timedelta(minutes=1))
    old = (NOW - timedelta(minutes=30)).isoformat()
    monkeypatch.setattr(
        detect,
        "_heartbeats",
        lambda: {"market": NOW.isoformat(), "news": old, "agents": old, "_busy_agents": {"run": "x"}},
    )
    (c,) = detect.data_feed(db, "XAUUSD", NOW, CFG)
    assert (
        c.title == "The news worker has stopped reporting" and "docker compose restart news-worker" in c.body
    )


def test_rule_is_listed_with_defaults(db):  # noqa: F811
    cfg = rules.config(db)["data_feed"]
    assert cfg["enabled"] and cfg["max_quote_age_minutes"] == 20


def test_only_one_alert_scan_runs_at_a_time(monkeypatch):
    monkeypatch.setattr(alert_tasks, "LOCK", f"hq:lock:test-{uuid.uuid4().hex[:8]}")
    with alert_tasks.one_scan_at_a_time() as first:
        assert first
        import redis

        r = redis.Redis.from_url(get_settings().redis_url)
        assert not r.lock(alert_tasks.LOCK, timeout=5, blocking_timeout=0.1).acquire()
    assert r.lock(alert_tasks.LOCK, timeout=5, blocking_timeout=0.1).acquire()
