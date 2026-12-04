"""Phase 6 paper account against the real Postgres, with SIMULATED prices and decisions.

Shows the rules working end to end (approved decision -> order -> fill after latency -> exit, refusals with
reasons, one position at a time, frozen history). It is NOT evidence of how the paper account does on real
market data: that needs real approved BUY/SELL decisions and real prices.
"""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.core.config import get_settings
from app.models import (
    AnalysisRunRow,
    CandleRow,
    ConsensusReportRow,
    MarketSnapshotRow,
    PaperOrderRow,
    PaperPositionRow,
    QuoteRow,
    SystemEvent,
)
from app.paper import service
from tests.integration.test_market_data import db, oanda_primary  # noqa: F401

pytestmark = pytest.mark.integration
SYM = "XAUUSD"


@pytest.fixture(autouse=True)
def cfg(monkeypatch, oanda_primary):  # noqa: F811
    s = get_settings()
    for k, v in (
        ("paper_trading_enabled", True),
        ("paper_starting_balance", 10_000.0),
        ("paper_spread_usd", 0.40),
        ("paper_slippage_usd", 0.10),
        ("paper_commission_per_oz", 0.0),
        ("paper_swap_long_per_oz", 0.40),
        ("paper_swap_short_per_oz", 0.10),
        ("paper_latency_seconds", 2.0),
        ("paper_tp_trade_through_usd", 0.10),
        ("paper_order_ttl_minutes", 30),
        ("paper_signal_max_age_minutes", 20),
        ("paper_max_hold_hours", 72.0),
        ("paper_max_leverage", 10.0),
        ("paper_min_qty_oz", 0.01),
        ("risk_per_trade_pct", 1.0),
        ("risk_min_rr", 1.0),
    ):
        monkeypatch.setattr(s, k, v)
    # A fresh account per test, so nothing stored by a running stack interferes.
    monkeypatch.setattr(service, "ACCOUNT", f"test-{uuid.uuid4().hex[:8]}")


@pytest.fixture
def t0(db):  # noqa: F811
    """A time after the test account is created (the account only acts on decisions made after it exists)."""
    service.account(db)
    t = datetime.now(UTC) + timedelta(minutes=5)
    return t.replace(minute=t.minute - t.minute % 5, second=0, microsecond=0)


def decision(db, at, side="long", stop=1990.0, target=2020.0, approved=True):  # noqa: F811
    snap = MarketSnapshotRow(instrument=SYM, payload={}, data_quality={}, validation_status="valid")
    db.add(snap)
    db.flush()
    run = AnalysisRunRow(instrument=SYM, snapshot_id=snap.id, status="completed", trigger="manual")
    db.add(run)
    db.flush()
    name = "BUY" if side == "long" else "SELL"
    plan = {"side": side, "entry": 2000.0, "stop": stop, "target": target, "reward_risk": 2.0}
    c = ConsensusReportRow(
        run_id=run.id,
        instrument=SYM,
        decision=name if approved else "NO_TRADE",
        pre_veto_decision=name,
        risk_status="approved" if approved else "vetoed",
        approved=approved,
        veto_reasons=[] if approved else ["stop too wide"],
        no_trade_reasons=[],
        trade_plan=plan,
        created_at=at,
    )
    db.add(c)
    db.commit()
    return c


def quote(db, at, mid):  # noqa: F811
    db.add(
        QuoteRow(
            instrument=SYM,
            provider="oanda",
            ts=at,
            bid=D(str(mid - 0.2)),
            ask=D(str(mid + 0.2)),
            tradeable=True,
            retrieved_at=at,
            validation_status="valid",
            quote_type="bid_ask",
        )
    )
    db.commit()


def m5(db, at, o, h, lo, c):  # noqa: F811
    db.add(
        CandleRow(
            instrument=SYM,
            timeframe="M5",
            provider="oanda",
            ts=at,
            open=D(str(o)),
            high=D(str(h)),
            low=D(str(lo)),
            close=D(str(c)),
            volume=0,
            complete=True,
            retrieved_at=at,
            validation_status="valid",
        )
    )
    db.commit()


def orders(db):  # noqa: F811
    a = service.account(db)
    return db.scalars(select(PaperOrderRow).where(PaperOrderRow.account_id == a.id)).all()


def positions(db):  # noqa: F811
    a = service.account(db)
    return db.scalars(
        select(PaperPositionRow)
        .where(PaperPositionRow.account_id == a.id)
        .order_by(PaperPositionRow.opened_at)
    ).all()


def test_approved_decision_fills_after_latency_then_hits_target(db, t0):  # noqa: F811
    c = decision(db, t0)
    quote(db, t0, 1999.0)  # before the order is sent: must not be used
    r = service.tick(db, SYM, t0 + timedelta(seconds=10))
    assert r["actions"] == ["BUY: order pending"]
    assert orders(db)[0].status == "pending" and positions(db) == []

    quote(db, t0 + timedelta(seconds=40), 2000.0)
    service.tick(db, SYM, t0 + timedelta(minutes=1))
    (o,) = orders(db)
    assert o.status == "filled" and o.consensus_id == c.id
    assert o.filled_at == t0 + timedelta(seconds=40)
    assert float(o.fill_price) == pytest.approx(2000.30)  # the ask (2000.20) plus slippage
    (p,) = positions(db)
    # 1% of 10,000 over (10.30 to the stop + 0.30 exit costs) per oz = 9.43 oz, rounded down
    assert p.status == "open" and float(p.qty) == pytest.approx(9.43)
    assert p.rr_at_fill == pytest.approx(round((2020 - 2000.30) / (2000.30 - 1990), 2))

    # The bar containing the fill is ignored; the next bar's high only touches the target; the one after trades through.
    m5(db, t0, 2000, 2000, 1980, 1995)
    m5(db, t0 + timedelta(minutes=5), 2001, 2020.20, 2000, 2010)
    service.tick(db, SYM, t0 + timedelta(minutes=10))
    assert positions(db)[0].status == "open"
    m5(db, t0 + timedelta(minutes=10), 2010, 2020.40, 2009, 2015)
    service.tick(db, SYM, t0 + timedelta(minutes=15))
    (p,) = positions(db)
    assert (p.status, p.exit_reason, float(p.exit_price)) == ("closed", "target", 2020.0)
    assert float(p.net_pnl) == pytest.approx((2020 - 2000.30) * 9.43 - float(p.swap), abs=0.01)
    assert float(p.execution_cost) > 0 and p.r_multiple > 1.5

    v = service.view(db, SYM)
    assert v["account"]["balance"] == pytest.approx(10_000 + float(p.net_pnl), abs=0.01)
    perf = service.performance(db)
    assert perf["summary"]["trades"] == 1 and perf["summary"]["win_rate_pct"] == 100.0
    kinds = [e.event_type for e in db.scalars(select(SystemEvent).where(SystemEvent.source == "paper")).all()]
    assert "paper.entry" in kinds and "paper.exit" in kinds


def test_price_gaps_through_a_paper_stop_loss(db, t0):  # noqa: F811
    """Required scenario: the market opens far below the stop. The loss is the gap, not the planned stop."""
    decision(db, t0)
    quote(db, t0 + timedelta(seconds=30), 2000.0)
    service.tick(db, SYM, t0 + timedelta(seconds=10))
    service.tick(db, SYM, t0 + timedelta(minutes=1))
    m5(db, t0 + timedelta(minutes=5), 2000, 2002, 1995, 1996)
    m5(db, t0 + timedelta(minutes=10), 1975, 1978, 1970, 1972)  # opens 15 below the 1990 stop
    service.tick(db, SYM, t0 + timedelta(minutes=15))
    (p,) = positions(db)
    assert p.exit_reason == "gap_stop"
    assert float(p.exit_price) == pytest.approx(1975 - 0.20 - 0.10)
    assert p.r_multiple < -2  # far worse than the planned -1 R
    assert float(p.net_pnl) == pytest.approx((1974.70 - 2000.30) * float(p.qty) - float(p.swap), abs=0.01)


def test_decisions_that_are_not_approved_create_no_order(db, t0):  # noqa: F811
    decision(db, t0, approved=False)
    quote(db, t0 + timedelta(seconds=30), 2000.0)
    service.tick(db, SYM, t0 + timedelta(minutes=1))
    assert orders(db) == [] and positions(db) == []


def test_stale_decision_is_refused_with_a_reason(db, t0):  # noqa: F811
    decision(db, t0)
    service.tick(db, SYM, t0 + timedelta(minutes=45))
    (o,) = orders(db)
    assert o.status == "rejected" and "min old" in o.reason


def test_fill_beyond_the_stop_or_poor_rr_is_refused(db, t0):  # noqa: F811
    decision(db, t0)
    service.tick(db, SYM, t0)
    quote(db, t0 + timedelta(seconds=30), 2015.0)  # ran most of the way to the target before the fill
    service.tick(db, SYM, t0 + timedelta(minutes=1))
    (o,) = orders(db)
    assert o.status == "rejected" and "reward:risk at the fill price" in o.reason
    assert positions(db) == []


def test_unfilled_order_expires(db, t0):  # noqa: F811
    decision(db, t0)
    service.tick(db, SYM, t0)
    service.tick(db, SYM, t0 + timedelta(minutes=31))  # no price ever arrived (market closed)
    (o,) = orders(db)
    assert o.status == "cancelled" and "no price observed" in o.reason


def test_one_position_at_a_time_and_opposite_decision_reverses(db, t0):  # noqa: F811
    decision(db, t0)
    quote(db, t0 + timedelta(seconds=30), 2000.0)
    service.tick(db, SYM, t0)
    service.tick(db, SYM, t0 + timedelta(minutes=1))
    assert len(positions(db)) == 1

    decision(db, t0 + timedelta(minutes=2))  # same direction again: refused
    service.tick(db, SYM, t0 + timedelta(minutes=2))
    assert any("already open" in (o.reason or "") for o in orders(db))

    decision(db, t0 + timedelta(minutes=3), side="short", stop=2012.0, target=1980.0)
    service.tick(db, SYM, t0 + timedelta(minutes=3))
    quote(db, t0 + timedelta(minutes=3, seconds=30), 2002.0)
    service.tick(db, SYM, t0 + timedelta(minutes=4))
    long_, short = positions(db)
    assert long_.status == "closed" and long_.exit_reason == "opposite_signal"
    assert float(long_.exit_price) == pytest.approx(2001.70)  # the bid less slippage
    assert short.status == "open" and short.side == "short"
    assert float(short.entry_price) == pytest.approx(2001.70)


def test_history_is_frozen_and_constraints_hold(db, t0):  # noqa: F811
    decision(db, t0)
    quote(db, t0 + timedelta(seconds=30), 2000.0)
    service.tick(db, SYM, t0)
    service.tick(db, SYM, t0 + timedelta(minutes=1))
    m5(db, t0 + timedelta(minutes=5), 1985, 1986, 1984, 1985)
    service.tick(db, SYM, t0 + timedelta(minutes=10))
    (p,) = positions(db)
    (o,) = orders(db)
    assert p.status == "closed"
    for sql in (
        f"update paper_positions set net_pnl = 999 where id = '{p.id}'",
        f"update paper_orders set fill_price = 1 where id = '{o.id}'",
        f"delete from paper_orders where id = '{o.id}'",
        f"update paper_accounts set starting_balance = 1 where id = '{p.account_id}'",
    ):
        with pytest.raises(DBAPIError):
            db.execute(text(sql))
        db.rollback()

    # A second open order for the same decision, and a second open position, are refused by the database.
    with pytest.raises(IntegrityError):
        db.add(
            PaperOrderRow(
                account_id=o.account_id,
                consensus_id=o.consensus_id,
                instrument=SYM,
                purpose="open",
                side="buy",
                status="pending",
                requested_at=t0,
                plan={},
            )
        )
        db.flush()
    db.rollback()
    with pytest.raises(IntegrityError):
        db.add(
            PaperOrderRow(
                account_id=o.account_id,
                instrument=SYM,
                purpose="open",
                side="buy",
                status="filled",
                requested_at=t0,
                plan={},
            )
        )
        db.flush()  # filled without a price
    db.rollback()


def test_disabled_does_nothing(db, t0, monkeypatch):  # noqa: F811
    monkeypatch.setattr(get_settings(), "paper_trading_enabled", False)
    decision(db, t0)
    assert service.tick(db, SYM, t0) == {"status": "disabled"}
    assert orders(db) == []


def test_paper_tick_is_scheduled_only_when_enabled():
    from app.workers.celery_app import build_schedule

    assert "paper-tick-XAUUSD" not in build_schedule(False, "twelvedata")
    s = build_schedule(False, "twelvedata", 0, 0, True)["paper-tick-XAUUSD"]
    assert s["task"] == "hq.paper.tick" and s["schedule"] == 60.0
