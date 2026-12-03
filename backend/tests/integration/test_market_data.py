"""Market-data persistence, dedupe and snapshot gating against the real Postgres.

Every test runs inside a transaction that is rolled back, so no test data is left in the database.
BTCUSD is used for snapshot scenarios because no provider feeds it yet, making results deterministic.
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.data import ingest, queries, snapshot
from app.data.types import Candle, EconomicEventRecord, NewsRecord, Quote
from app.db.session import get_engine
from app.models import CandleRow, EconomicEventRow, NewsItemRow

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def oanda_primary(monkeypatch):
    """These scenarios seed bars labelled provider="oanda", so pin it as the primary provider."""
    monkeypatch.setattr(get_settings(), "market_data_provider", "oanda")
    monkeypatch.setattr(get_settings(), "quote_max_age_seconds", 0)


@pytest.fixture
def db():
    conn = get_engine().connect()
    trans = conn.begin()
    s = Session(bind=conn, join_transaction_mode="create_savepoint")
    try:
        yield s
    finally:
        s.close()
        trans.rollback()
        conn.close()


def now():
    return datetime.now(UTC).replace(second=0, microsecond=0)


def bar(sym, tf, ts, c="100", complete=True, provider="oanda"):
    return Candle(sym, tf, ts, D(99), D(101), D(98), D(c), 10, complete, provider, now())


def floor5(t):
    return t - timedelta(minutes=t.minute % 5)


def test_candle_upsert_is_idempotent_and_complete_bars_immutable(db):
    t0 = floor5(now()) - timedelta(hours=1)
    bars = [bar("BTCUSD", "M5", t0 + timedelta(minutes=5 * i)) for i in range(5)]
    ingest.store_candles(db, bars, now())
    ingest.store_candles(db, bars, now())  # repeat: no duplicates
    q = select(func.count()).select_from(CandleRow).where(CandleRow.instrument == "BTCUSD")
    assert db.scalar(q) == 5
    # a provider re-sending a *complete* bar with a different close must not rewrite history
    ingest.store_candles(db, [bar("BTCUSD", "M5", t0, c="100.5")], now())
    row = db.get(CandleRow, ("BTCUSD", "M5", "oanda", t0))
    assert row.close == D(100)


def test_incomplete_bar_is_updated_when_completed(db):
    t = floor5(now())
    ingest.store_candles(db, [bar("BTCUSD", "M5", t, c="100", complete=False)], now())
    ingest.store_candles(db, [bar("BTCUSD", "M5", t, c="100.7", complete=True)], now())
    row = db.get(CandleRow, ("BTCUSD", "M5", "oanda", t))
    assert row.complete and row.close == D("100.7")


def test_rejected_bars_are_stored_for_audit_but_flagged(db):
    t = floor5(now()) - timedelta(minutes=30)
    bad = Candle("BTCUSD", "M5", t, D(100), D(90), D(95), D(100), 1, True, "oanda", now())
    res = ingest.store_candles(db, [bad], now())
    assert res["rejected"] == 1
    assert db.get(CandleRow, ("BTCUSD", "M5", "oanda", t)).validation_status == "rejected"


def test_news_dedupe_across_syndicated_copies(db):
    t = now() - timedelta(minutes=10)
    a = NewsRecord(
        "finnhub",
        "zz-test-1",
        "Reuters",
        "https://a.example/x",
        "Gold hits record as dollar slides",
        "",
        "general",
        t,
        now(),
    )
    b = NewsRecord(
        "finnhub",
        "zz-test-2",
        "Yahoo",
        "https://b.example/y",
        "Gold hits record, as dollar slides!",
        "",
        "general",
        t,
        now(),
    )
    res = ingest.store_news(db, [a, b], now())
    again = ingest.store_news(db, [a], now())
    assert res["inserted"] == 1 and res["duplicates"] == 1 and again["inserted"] == 0
    row = db.scalars(select(NewsItemRow).where(NewsItemRow.provider_id == "zz-test-1")).one()
    assert "gold" in row.topics and "dollar" in row.topics


def test_calendar_upsert_records_actual_when_released(db):
    when = now() + timedelta(days=3)
    ev = EconomicEventRecord(
        "test", "US", "ZZ test CPI", when, True, "high", None, D("0.3"), D("0.2"), "%", now()
    )
    ingest.store_events(db, [ev])
    released = EconomicEventRecord(
        "test", "US", "ZZ test CPI", when, True, "high", D("0.4"), D("0.3"), D("0.2"), "%", now()
    )
    ingest.store_events(db, [released])
    rows = db.scalars(select(EconomicEventRow).where(EconomicEventRow.event == "ZZ test CPI")).all()
    assert len(rows) == 1 and rows[0].actual == D("0.4")


# ---- workflow steps 1-2: snapshot gating ----


def test_snapshot_rejected_when_no_data(db):
    snap = snapshot.build(db, "BTCUSD")
    assert snap.validation_status == "rejected"
    assert "quote:missing" in snap.data_quality["blocking"]
    assert any(b.startswith("candles_H1") for b in snap.data_quality["blocking"])


def _floor(t: datetime, secs: int) -> datetime:
    return datetime.fromtimestamp(int(t.timestamp()) // secs * secs, UTC)


def _seed_fresh(db, stale_by: timedelta = timedelta(0)):
    t_now = now() - stale_by
    for tf, minutes in (("M5", 5), ("M15", 15), ("M30", 30), ("H1", 60), ("H4", 240)):
        base = _floor(t_now, minutes * 60)
        ingest.store_candles(
            db, [bar("BTCUSD", tf, base - timedelta(minutes=minutes * i)) for i in range(60)], now()
        )
    d0 = _floor(t_now, 86400)
    ingest.store_candles(db, [bar("BTCUSD", "D1", d0 - timedelta(days=i)) for i in range(30)], now())
    w0 = d0 - timedelta(days=d0.weekday())
    ingest.store_candles(db, [bar("BTCUSD", "W1", w0 - timedelta(weeks=i)) for i in range(20)], now())
    ingest.store_quotes(db, [Quote("BTCUSD", t_now, D("99.9"), D("100.1"), True, "oanda", now())], now())


def test_snapshot_accepted_with_fresh_data(db):
    _seed_fresh(db)
    snap = snapshot.build(db, "BTCUSD")
    assert snap.data_quality["blocking"] == [], snap.data_quality
    assert snap.validation_status in ("valid", "warning")
    assert snap.payload["quote"]["instrument"] == "BTCUSD"


def test_snapshot_rejected_when_data_goes_stale(db):
    _seed_fresh(db, stale_by=timedelta(hours=6))
    snap = snapshot.build(db, "BTCUSD")
    assert snap.validation_status == "rejected"
    assert "quote:stale" in snap.data_quality["blocking"]
    assert "candles_M15:stale" in snap.data_quality["blocking"]


def test_snapshots_are_append_only(db):
    snap = snapshot.build(db, "BTCUSD")
    with pytest.raises(DBAPIError, match="append-only"):
        db.execute(text("update market_snapshots set validation_status='valid' where id=:i"), {"i": snap.id})
        db.flush()


def test_candles_is_hypertable():
    with get_engine().connect() as c:
        names = (
            c.execute(text("select hypertable_name from timescaledb_information.hypertables")).scalars().all()
        )
    assert {"candles", "quotes"} <= set(names)


def test_last_price_quote_served_without_spread(db, monkeypatch):
    monkeypatch.setattr(get_settings(), "market_data_provider", "twelvedata")
    t = now()
    q = Quote("BTCUSD", t, D("100.5"), D("100.5"), True, "twelvedata", now(), quote_type="last")
    ingest.store_quotes(db, [q], now())
    served = next(x for x in queries.latest_quotes(db) if x["instrument"] == "BTCUSD")
    assert served["quote_type"] == "last" and served["spread"] is None and served["mid"] == 100.5


def test_twelvedata_candles_served_with_no_volume_type(db, monkeypatch):
    monkeypatch.setattr(get_settings(), "market_data_provider", "twelvedata")
    t0 = _floor(now(), 3600)
    ingest.store_candles(
        db, [bar("BTCUSD", "H1", t0 - timedelta(hours=i), provider="twelvedata") for i in range(5)], now()
    )
    served = queries.candles(db, "BTCUSD", "H1")
    assert served["provider"] == "twelvedata" and served["volume_type"] == "none"
    assert len(served["candles"]) == 5
    assert queries.candles(db, "BTCUSD", "H1", provider="oanda")["candles"] == []


def test_quote_max_age_follows_provider(monkeypatch):
    monkeypatch.setattr(get_settings(), "market_data_provider", "twelvedata")
    assert snapshot.quote_max_age() == timedelta(seconds=420)
    monkeypatch.setattr(get_settings(), "market_data_provider", "oanda")
    assert snapshot.quote_max_age() == timedelta(seconds=90)
    monkeypatch.setattr(get_settings(), "quote_max_age_seconds", 600)
    assert snapshot.quote_max_age() == timedelta(seconds=600)
