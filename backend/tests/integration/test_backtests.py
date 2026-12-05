"""Backtests against real Postgres. The candles are invented (dated 2019, inside a rolled-back transaction)
to exercise storage, validation and immutability; they say nothing about real gold prices."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.backtest import service
from app.data import queries
from app.models import BacktestRunRow, CandleRow
from tests.integration.test_market_data import db  # noqa: F401
from tests.test_backtest_engine import series

pytestmark = pytest.mark.integration
T0 = datetime(2019, 1, 7, tzinfo=UTC)


def _store(db, n_h1=4 * 700):  # noqa: F811
    prov = queries.primary_provider()
    h1 = [b.__class__(T0 + (b.ts - series(1)[0].ts), b.open, b.high, b.low, b.close) for b in series(n_h1)]
    rows = []
    for tf, step, bars in (("H1", 1, h1), ("H4", 4, None)):
        if bars is None:
            bars = []
            for k in range(0, len(h1) - 3, 4):
                g = h1[k : k + 4]
                bars.append(
                    g[0].__class__(
                        g[0].ts, g[0].open, max(x.high for x in g), min(x.low for x in g), g[-1].close
                    )
                )
        for b in bars:
            rows.append(
                CandleRow(
                    instrument="XAUUSD",
                    timeframe=tf,
                    provider=prov,
                    ts=b.ts,
                    open=Decimal(f"{b.open:.4f}"),
                    high=Decimal(f"{b.high:.4f}"),
                    low=Decimal(f"{b.low:.4f}"),
                    close=Decimal(f"{b.close:.4f}"),
                    volume=None,
                    volume_type="none",
                    complete=True,
                    retrieved_at=datetime.now(UTC),
                    validation_status="valid",
                    validation_issues=[],
                )
            )
    db.add_all(rows)
    db.flush()
    return h1


def _clear_running(db):  # noqa: F811
    db.execute(
        text(
            "UPDATE backtest_runs SET status='failed', error='test cleanup' WHERE status IN ('queued','running')"
        )
    )


def test_rules_run_is_stored_and_then_immutable(db):  # noqa: F811
    _clear_running(db)
    h1 = _store(db)
    start = (T0 + timedelta(hours=4 * 320)).date().isoformat()
    end = h1[-1].ts.date().isoformat()
    row = service.create(
        db, "rules", {"start": start, "end": end, "signal": "h4_structure", "settings": {"risk_min_rr": 1.0}}
    )
    assert row.status == "queued" and row.params["settings"]["risk_min_rr"] == 1.0
    assert row.params["changed"] == ["risk_min_rr"] or service.runtime.effective()["risk_min_rr"] == 1.0
    with pytest.raises(service.Busy):
        service.create(db, "rules", {"start": start, "end": end})
    out = service.execute(db, str(row.id))
    assert out["ok"], out
    db.refresh(row)
    assert row.status == "done" and row.result["summary"]["trades"] > 0
    assert any("event" in w for w in row.result["warnings"]) or row.result["warnings"] == []
    assert row.result["notes"][0].startswith("Directions come from a mechanical rule")
    full = service.serialize(row, full=True)
    assert full["headline"]["trades"] == row.result["summary"]["trades"]

    with pytest.raises(DBAPIError, match="finished backtest"), db.begin_nested():
        db.execute(text("UPDATE backtest_runs SET status='failed' WHERE id=:i"), {"i": row.id})
    with pytest.raises(DBAPIError, match="cannot be deleted"), db.begin_nested():
        db.execute(text("DELETE FROM backtest_runs WHERE id=:i"), {"i": row.id})


def test_not_enough_history_fails_with_a_reason(db):  # noqa: F811
    _clear_running(db)
    _store(db, n_h1=4 * 100)
    d = T0.date().isoformat()
    row = service.create(db, "rules", {"start": d, "end": (T0 + timedelta(days=10)).date().isoformat()})
    out = service.execute(db, str(row.id))
    assert not out["ok"] and "300 stored H4 bars" in out["error"]
    db.refresh(row)
    assert row.status == "failed"


def test_invalid_parameters_are_refused(db):  # noqa: F811
    with pytest.raises(ValueError, match="unknown parameter"):
        service.validate(
            "rules", {"start": "2019-01-01", "end": "2019-02-01", "settings": {"trading_mode": "live"}}
        )
    with pytest.raises(ValueError, match="between"):
        service.validate(
            "rules", {"start": "2019-01-01", "end": "2019-02-01", "settings": {"risk_min_rr": 99}}
        )
    with pytest.raises(ValueError, match="before the start"):
        service.validate("rules", {"start": "2019-02-01", "end": "2019-01-01"})
    with pytest.raises(ValueError, match="signal"):
        service.validate("rules", {"start": "2019-01-01", "end": "2019-02-01", "signal": "magic"})
    with pytest.raises(ValueError, match="STRONG threshold"):
        service.validate(
            "replay", {"start": "2019-01-01", "end": "2019-02-01", "settings": {"consensus_threshold": 0.85}}
        )


def test_replay_without_decisions_fails_with_a_reason(db):  # noqa: F811
    _clear_running(db)
    row = service.create(db, "replay", {"start": "2019-01-01", "end": "2019-01-31"})
    out = service.execute(db, str(row.id))
    assert out == {"ok": False, "error": "no stored team decisions in this period"}


def test_history_load_lock_and_cooldown(db):  # noqa: F811
    db.execute(text("DELETE FROM app_settings WHERE key=:k"), {"k": service.HISTORY_KEY})
    assert service.history_allowed(db) == (True, None)
    service.mark_requested(db)
    ok, why = service.history_allowed(db)
    assert not ok and "last 5 minutes" in why
    service.record_history(db, {"ok": False, "error": "not_configured"})
    assert service.history_allowed(db) == (True, None)  # a failed load does not start the wait
    assert service.coverage(db)["history_last"]["error"] == "not_configured"
    service.mark_requested(db)
    service.record_history(db, {"ok": True, "results": {"H1": {"stored": 10}}})
    ok, why = service.history_allowed(db)
    assert not ok and "loaded again after" in why


def test_coverage_and_options(db):  # noqa: F811
    _store(db)
    cov = service.coverage(db)
    assert cov["H1"]["bars"] >= 4 * 700 and cov["rules_earliest_start"]
    opts = service.options()
    assert {s["key"] for s in opts["signals"]} == {"h4_structure", "ema_trend"}
    assert {s["key"] for s in opts["rules_settings"]} == set(service.RULES_SETTINGS)


def test_stale_runs_are_expired(db):  # noqa: F811
    _clear_running(db)
    old = BacktestRunRow(
        kind="rules", status="running", params={}, created_at=datetime.now(UTC) - timedelta(hours=1)
    )
    db.add(old)
    db.flush()
    row = service.create(db, "rules", {"start": "2019-01-01", "end": "2019-01-02"})
    db.refresh(old)
    assert old.status == "failed" and row.status == "queued"
