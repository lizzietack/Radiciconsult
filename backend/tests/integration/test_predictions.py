"""Scoring stored judgements against stored prices (real Postgres, SIMULATED prices and judgements).

Shows the checks working end to end; it says nothing yet about how accurate the real agents are.
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app.models import (
    AnalysisRunRow,
    AnalystReportRow,
    CandleRow,
    ConsensusReportRow,
    JudgeVerdictRow,
    MarketSnapshotRow,
    PredictionOutcomeRow,
)
from app.predictions import service
from tests.integration.test_market_data import db, oanda_primary  # noqa: F401

pytestmark = pytest.mark.integration
SYM = "XAUUSD"
T0 = datetime(2026, 11, 30, 10, 0, tzinfo=UTC)  # a Monday, market open
NOW = T0 + timedelta(days=2)


@pytest.fixture(autouse=True)
def _p(oanda_primary):  # noqa: F811
    yield


def price(t: datetime) -> float:
    """2000 until T0, up to 2010 by T0+4h, to 2021 by T0+6h, then 2015."""
    h = (t - T0).total_seconds() / 3600
    if h <= 0:
        return 2000.0
    if h <= 4:
        return 2000 + 10 * h / 4
    if h <= 6:
        return 2010 + 11 * (h - 4) / 2
    return 2015.0


def seed_prices(db):  # noqa: F811
    for i in range(24):  # H1 range 4 -> band 2
        ts = T0 - timedelta(hours=24 - i)
        db.add(_bar("H1", ts, 2000, 2002, 1998, 2000))
    t = T0 - timedelta(hours=1)
    while t < T0 + timedelta(hours=30):
        o, c = price(t), price(t + timedelta(minutes=5))
        db.add(_bar("M5", t, o, max(o, c) + 0.5, min(o, c) - 0.5, c))
        t += timedelta(minutes=5)
    db.commit()


def _bar(tf, ts, o, h, lo, c):
    return CandleRow(
        instrument=SYM,
        timeframe=tf,
        provider="oanda",
        ts=ts,
        open=D(str(round(o, 4))),
        high=D(str(round(h, 4))),
        low=D(str(round(lo, 4))),
        close=D(str(round(c, 4))),
        volume=0,
        complete=True,
        retrieved_at=ts,
        validation_status="valid",
    )


def run(db):  # noqa: F811
    snap = MarketSnapshotRow(instrument=SYM, payload={}, data_quality={}, validation_status="valid")
    db.add(snap)
    db.flush()
    r = AnalysisRunRow(instrument=SYM, snapshot_id=snap.id, status="completed", trigger="manual")
    db.add(r)
    db.flush()
    return snap, r


def judge(db, snap, r, direction="BULLISH", horizon="4h", at=T0):  # noqa: F811
    j = JudgeVerdictRow(
        instrument=SYM,
        snapshot_id=snap.id,
        run_id=r.id,
        status="ok",
        direction=direction,
        confidence=70,
        verdict={"horizon": horizon},
        requested_model="test",
        effort="low",
        created_at=at,
    )
    db.add(j)
    return j


def consensus(db, r, proposed="BUY", approved=True, side="long", horizon="1d"):  # noqa: F811
    plan = {
        "side": side,
        "entry": 2000,
        "stop": 1990 if side == "long" else 2010,
        "target": 2020 if side == "long" else 1980,
        "reward_risk": 2.0,
        "horizon": horizon,
    }
    c = ConsensusReportRow(
        run_id=r.id,
        instrument=SYM,
        decision=proposed if approved else "NO_TRADE",
        pre_veto_decision=proposed,
        risk_status="approved" if approved else "vetoed",
        approved=approved,
        veto_reasons=[] if approved else ["test veto"],
        no_trade_reasons=[],
        trade_plan=plan,
        created_at=T0,
        judge_confidence=70,
    )
    db.add(c)
    return c


def report(db, r, stage, bias, role="technical", horizon="4h"):  # noqa: F811
    a = AnalystReportRow(
        run_id=r.id,
        role=role,
        stage=stage,
        status="ok",
        bias=bias,
        confidence=65,
        horizon=horizon,
        created_at=T0,
    )
    db.add(a)
    return a


def outcome(db, source_id):  # noqa: F811
    return db.scalars(select(PredictionOutcomeRow).where(PredictionOutcomeRow.source_id == source_id)).one()


def test_judgements_are_checked_against_the_price_at_the_end_of_their_horizon(db):  # noqa: F811
    seed_prices(db)
    snap, r = run(db)
    j4 = judge(db, snap, r, "BULLISH", "4h")
    bear = judge(db, snap, run(db)[1], "BEARISH", "1d")
    flat = judge(db, snap, run(db)[1], "NEUTRAL", "4h")
    week = judge(db, snap, run(db)[1], "BULLISH", "1w")
    buy = consensus(db, r)
    sell_vetoed = consensus(db, run(db)[1], "SELL", approved=False, side="short", horizon="4h")
    orig = report(db, r, "original", "bearish")
    rev = report(db, r, "revised", "bullish")
    db.commit()

    counts = service.score_due(db, SYM, NOW)
    assert counts["waiting"] >= 1  # the 1-week call is not due yet

    o = outcome(db, j4.id)
    assert (o.status, o.horizon, o.check_at) == ("scored", "4h", T0 + timedelta(hours=4))
    assert float(o.ref_price) == 2000 and float(o.outcome_price) == 2010 and float(o.band) == 2
    assert (o.realized, o.correct) == ("up", True)
    assert outcome(db, bear.id).correct is False
    assert outcome(db, flat.id).correct is False  # a 10-dollar move is not "no move"
    assert not db.scalars(select(PredictionOutcomeRow).where(PredictionOutcomeRow.source_id == week.id)).all()

    t = outcome(db, buy.id)
    assert (t.kind, t.direction, t.correct, t.path_hit, t.approved) == (
        "team",
        "bullish",
        True,
        "target",
        True,
    )
    v = outcome(db, sell_vetoed.id)
    assert (v.direction, v.correct, v.approved) == ("bearish", False, False)  # the veto was right
    assert outcome(db, orig.id).correct is False and outcome(db, rev.id).correct is True

    # The analyst's record counts the final (revised) view once per run.
    rec = service.track_record(db, SYM)["technical"]
    assert rec["n"] >= 1 and rec["hits"] >= 1

    # Scoring again changes nothing; outcomes cannot be edited or deleted.
    before = db.scalar(text("select count(*) from prediction_outcomes"))
    service.score_due(db, SYM, NOW)
    assert db.scalar(text("select count(*) from prediction_outcomes")) == before
    for sql in (
        f"update prediction_outcomes set correct = false where id = '{o.id}'",
        f"delete from prediction_outcomes where id = '{o.id}'",
    ):
        with pytest.raises(DBAPIError):
            db.execute(text(sql))
        db.rollback()

    s = service.summary(db, SYM)
    assert s["claude"]["scored"] >= 3 and s["team"]["approved"]["path"]["target"] >= 1
    assert "technical" in s["analysts"]


def test_no_price_near_the_judgement_is_recorded_as_unscorable(db):  # noqa: F811
    snap, r = run(db)
    j = judge(db, snap, r, "BULLISH", "4h", at=T0 - timedelta(days=10))
    db.commit()
    service.score_due(db, SYM, NOW)
    o = outcome(db, j.id)
    assert o.status == "unscorable" and "no price" in o.reason and o.correct is None


def test_no_trade_is_not_scored(db):  # noqa: F811
    snap, r = run(db)
    j = judge(db, snap, r, "NO_TRADE", "4h")
    db.commit()
    service.score_due(db, SYM, NOW)
    assert not db.scalars(select(PredictionOutcomeRow).where(PredictionOutcomeRow.source_id == j.id)).all()


def test_scoring_is_scheduled_when_enabled():
    from app.workers.celery_app import build_schedule

    assert "predictions-score-XAUUSD" not in build_schedule(False, "twelvedata")
    e = build_schedule(False, "twelvedata", 0, 0, False, True)["predictions-score-XAUUSD"]
    assert e["task"] == "hq.predictions.score"
