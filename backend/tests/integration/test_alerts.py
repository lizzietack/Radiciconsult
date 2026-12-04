"""Alert rules over stored data (real Postgres, SIMULATED prices, events and decisions).

Shows each rule firing once on the condition it watches; it says nothing about real alerts yet.
"""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app.alerts import detect, rules, service
from app.analysis import indicators as ind
from app.models import (
    AlertRow,
    AppSetting,
    CandleRow,
    EconomicEventRow,
    NewsItemRow,
    SystemEvent,
)
from app.workers.celery_app import build_schedule
from tests.integration.test_market_data import db, oanda_primary  # noqa: F401
from tests.integration.test_predictions import consensus, judge, run

pytestmark = pytest.mark.integration
SYM = "XAUUSD"
T0 = datetime(2026, 11, 30, 10, 0, tzinfo=UTC)  # a Monday


@pytest.fixture(autouse=True)
def _p(oanda_primary):  # noqa: F811
    yield


def cfg(db, key, **over):  # noqa: F811
    return rules.config(db)[key] | over


def bar(db, tf, ts, c, spread=0.5):  # noqa: F811
    db.add(
        CandleRow(
            instrument=SYM,
            timeframe=tf,
            provider="oanda",
            ts=ts,
            open=D(str(c)),
            high=D(str(c + spread)),
            low=D(str(c - spread)),
            close=D(str(c)),
            volume=0,
            complete=True,
            retrieved_at=ts,
            validation_status="valid",
        )
    )


def m5_path(db, start, end, price):  # noqa: F811
    t = start
    while t < end:
        bar(db, "M5", t, round(price(t), 2))
        t += timedelta(minutes=5)
    db.flush()


# ---------- price moves ----------


def test_price_move_fires_once_per_window_and_never_on_stale_prices(db):  # noqa: F811
    # Flat at 2000, then up 1% over the last hour.
    def p(t):
        mins = (t - (T0 - timedelta(minutes=60))).total_seconds() / 60
        return 2000 if mins <= 0 else 2000 + 20 * min(mins, 55) / 55

    m5_path(db, T0 - timedelta(hours=3), T0, p)
    c = cfg(db, "price_move")
    out = detect.price_move(db, SYM, T0, c)
    assert len(out) == 1
    assert out[0].title.startswith("XAUUSD up 1.00% in 60 min")
    assert "2000.00 → 2020.00" in out[0].body
    assert detect.price_move(db, SYM, T0, c | {"threshold_pct": 1.5}) == []
    assert detect.price_move(db, SYM, T0 + timedelta(minutes=40), c) == []  # last bar too old

    service_scan(db, ["price_move"], T0)
    service_scan(db, ["price_move"], T0 + timedelta(seconds=30))  # same data again
    assert alerts(db, "price_move") == 1


# ---------- consensus ----------


def _report(db, decision, at, disagreement=0.2):  # noqa: F811
    _, r = run(db)
    directional = decision not in ("NO_TRADE", "NEUTRAL_WAIT")
    c = consensus(db, r, proposed=decision if directional else "BUY", approved=directional)
    c.decision, c.created_at, c.disagreement, c.veto_reasons = decision, at, disagreement, []
    c.bullish_pct, c.bearish_pct, c.neutral_pct, c.voters = 40.0, 45.0, 15.0, 7
    db.flush()
    return c


def test_consensus_changes_and_disagreement(db):  # noqa: F811
    _report(db, "BUY", T0 - timedelta(hours=3))
    _report(db, "NO_TRADE", T0 - timedelta(hours=2))
    _report(db, "NEUTRAL_WAIT", T0 - timedelta(hours=1), disagreement=0.81)
    out = detect.consensus_change(db, SYM, T0, cfg(db, "consensus_change"))
    assert [a.title for a in out] == ["Consensus changed: BUY → NO TRADE"]
    out = detect.consensus_change(db, SYM, T0, cfg(db, "consensus_change", ignore_no_trade_wait=False))
    assert [a.title for a in out] == [
        "Consensus changed: BUY → NO TRADE",
        "Consensus changed: NO TRADE → NEUTRAL WAIT",
    ]

    out = detect.high_disagreement(db, SYM, T0, cfg(db, "high_disagreement"))
    assert len(out) == 1 and out[0].title == "Analysts split: disagreement 0.81"
    assert "45% bearish" in out[0].body
    assert detect.high_disagreement(db, SYM, T0, cfg(db, "high_disagreement", threshold=0.9)) == []


# ---------- invalidated hypotheses ----------


def test_invalidated_uses_the_stated_level_then_the_plan_stop(db):  # noqa: F811
    def p(t):
        return 2000 if t < T0 + timedelta(hours=1) else 1993 if t < T0 + timedelta(hours=3) else 1985

    m5_path(db, T0 - timedelta(hours=1), T0 + timedelta(hours=5), p)
    snap, r = run(db)
    v = judge(db, snap, r, "BULLISH", "1d", at=T0)
    v.verdict = {"horizon": "1d", "invalidation": "An H1 close below 1,995 or a hawkish Fed surprise"}
    db.flush()
    out = detect.invalidated(db, SYM, T0 + timedelta(hours=2), {})
    assert len(out) == 1 and out[0].severity == "critical"
    assert out[0].title == "Claude's bullish call is invalidated: 1993.00 closed below 1995.00"
    assert out[0].payload["level_source"] == "its stated invalidation"
    assert out[0].dedupe_key == f"invalidated:{v.id}"
    assert detect.invalidated(db, SYM, T0 + timedelta(minutes=50), {}) == []  # not yet

    # A newer call naming no price: the trade plan's stop (1990) is the level. 1993 does not break it,
    # 1985 does.
    _, r2 = run(db)
    v2 = judge(db, snap, r2, "BULLISH", "1d", at=T0 + timedelta(minutes=10))
    v2.verdict = {"horizon": "1d", "invalidation": "a hawkish Fed surprise"}
    consensus(db, r2, "BUY")
    db.flush()
    assert detect.invalidated(db, SYM, T0 + timedelta(hours=2), {}) == []
    out = detect.invalidated(db, SYM, T0 + timedelta(hours=4), {})
    assert [a.payload["level_source"] for a in out] == ["the trade plan's stop"]
    assert out[0].payload["level"] == 1990

    # A newer neutral verdict replaces the call: nothing to invalidate.
    judge(db, snap, r2, "NEUTRAL", "1d", at=T0 + timedelta(hours=4, minutes=30))
    db.flush()
    assert detect.invalidated(db, SYM, T0 + timedelta(hours=5), {}) == []


# ---------- paper, news, calendar, structure ----------


def test_paper_events(db):  # noqa: F811
    for et in ("paper.entry", "paper.exit", "paper.rejected"):
        db.add(
            SystemEvent(
                level="info",
                source="paper",
                event_type=et,
                message=f"Paper {et}",
                payload={"position_id": "p1", "net_pnl": 5},
                occurred_at=T0 - timedelta(minutes=5),
            )
        )
    db.flush()
    out = detect.paper_trade(db, SYM, T0, cfg(db, "paper_trade"))
    assert sorted(a.title for a in out) == ["Paper paper.entry", "Paper paper.exit", "Paper paper.rejected"]
    assert out[0].payload.get("position_id") == "p1" and "net_pnl" not in out[0].payload
    out = detect.paper_trade(db, SYM, T0, cfg(db, "paper_trade", include_rejected=False))
    assert len(out) == 2


def test_breaking_news_matches_topics_and_age(db):  # noqa: F811
    def news(title, topics, age):
        db.add(
            NewsItemRow(
                provider="test",
                source="Wire",
                url="https://example.invalid/" + uuid.uuid4().hex,
                title=title,
                published_at=T0 - timedelta(minutes=age),
                retrieved_at=T0,
                topics=topics,
                relevance=len(topics),
                content_hash=uuid.uuid4().hex + uuid.uuid4().hex,
                validation_status="valid",
            )
        )

    news("Missile strike escalates conflict", ["geopolitics"], 10)
    news("Old sanctions story", ["geopolitics"], 300)
    news("Fed holds rates", ["fed"], 10)
    db.flush()
    out = detect.breaking_news(db, SYM, T0, cfg(db, "breaking_news"))
    assert [a.title for a in out] == ["Missile strike escalates conflict"]
    out = detect.breaking_news(db, SYM, T0, cfg(db, "breaking_news", topics=["fed", "geopolitics"]))
    assert len(out) == 2


def test_economic_event_before_and_after_release(db):  # noqa: F811
    e = EconomicEventRow(
        provider="test",
        country="US",
        event="CPI y/y",
        scheduled_at=T0 + timedelta(minutes=20),
        time_known=True,
        importance="high",
        forecast=D("2.9"),
        previous=D("3.0"),
        unit="%",
        retrieved_at=T0,
    )
    db.add(e)
    db.flush()
    c = cfg(db, "economic_event")
    out = detect.economic_event(db, SYM, T0, c)
    assert [a.title for a in out] == ["US CPI y/y due in 20 min (high importance)"]
    assert "not confirmed" not in out[0].body
    assert detect.economic_event(db, SYM, T0 - timedelta(minutes=30), c) == []  # outside the lead time
    e.actual = D("3.2")
    db.flush()
    out = detect.economic_event(db, SYM, T0 + timedelta(minutes=25), c)
    assert [a.title for a in out] == ["US CPI y/y released: 3.2%"]
    assert out[0].body == "vs forecast 2.9, previous 3."


def test_unconfirmed_release_time_still_warns_and_says_so(db):  # noqa: F811
    # FRED gives the date only; the event is stored at the standard release time with time_known=False.
    db.add(
        EconomicEventRow(
            provider="fred",
            country="US",
            event="Employment Situation (NFP, unemployment)",
            scheduled_at=T0 + timedelta(minutes=10),
            time_known=False,
            importance="high",
            retrieved_at=T0,
        )
    )
    db.flush()
    out = detect.economic_event(db, SYM, T0, cfg(db, "economic_event"))
    assert [a.title for a in out] == [
        "US Employment Situation (NFP, unemployment) due in 10 min (high importance)"
    ]
    assert "not confirmed for this release" in out[0].body and out[0].payload["time_known"] is False


def test_structure_change_alerts_on_a_change_only(db):  # noqa: F811
    start = T0 - timedelta(hours=4 * 60)
    for i in range(60):
        base = 2000 + 2 * i
        bar(db, "H4", start + timedelta(hours=4 * i), base + (0, 3, 6, 3, 0, -3)[i % 6], spread=1)
    db.flush()
    assert ind.structure(detect._bars(db, SYM, "H4", start, T0))["trend"] == "up"
    row = db.get(AppSetting, detect.STRUCTURE_STATE_KEY)
    state = {"XAUUSD:H4": {"trend": "down"}}
    if row:
        row.value = state
    else:
        db.add(AppSetting(key=detect.STRUCTURE_STATE_KEY, value=state))
    db.flush()
    c = cfg(db, "structure_change", timeframes=["H4"])
    out = detect.structure_change(db, SYM, T0, c)
    assert [a.title for a in out] == ["XAUUSD H4 structure changed: down → up"]
    assert detect.structure_change(db, SYM, T0, c) == []  # state is now "up"


# ---------- storage ----------


def service_scan(db, only, now):  # noqa: F811
    keep = {k: v for k, v in detect.DETECTORS.items() if k in only}
    orig = dict(detect.DETECTORS)
    detect.DETECTORS.clear()
    detect.DETECTORS.update(keep)
    try:
        return service.scan(db, SYM, now)
    finally:
        detect.DETECTORS.clear()
        detect.DETECTORS.update(orig)


def alerts(db, rule):  # noqa: F811
    return len(db.scalars(select(AlertRow).where(AlertRow.rule == rule)).all())


def test_scan_stores_once_isolates_failures_and_respects_switches(db, monkeypatch):  # noqa: F811
    def boom(*_):
        raise RuntimeError("bad data")

    monkeypatch.setitem(detect.DETECTORS, "high_disagreement", boom)
    _report(db, "BUY", T0 - timedelta(hours=2))
    _report(db, "SELL", T0 - timedelta(hours=1))
    res = service_scan(db, ["consensus_change", "high_disagreement"], T0)
    assert res["created"] == 1 and res["delivered"] == {"dashboard": 1}
    assert "bad data" in res["errors"]["high_disagreement"]

    rules.update(db, "consensus_change", {"enabled": False})
    _report(db, "BUY", T0 - timedelta(minutes=30))
    assert service_scan(db, ["consensus_change"], T0)["created"] == 0
    rules.update(db, "consensus_change", {"enabled": True})
    assert service_scan(db, ["consensus_change"], T0)["created"] == 1
    assert alerts(db, "consensus_change") == 2


def test_alerts_are_append_only_and_read_state_is_separate(db):  # noqa: F811
    _report(db, "BUY", T0 - timedelta(hours=2))
    _report(db, "SELL", T0 - timedelta(hours=1))
    service.mark_read(db, T0 - timedelta(days=1))
    service_scan(db, ["consensus_change"], T0)
    f = service.feed(db, 10, "consensus_change")
    assert f["items"][0]["unread"] is True and f["items"][0]["rule_label"] == "Consensus changes"
    unread = f["unread"]
    assert unread >= 1
    service.mark_read(db, T0)
    assert service.feed(db, 10, "consensus_change")["items"][0]["unread"] is False
    service.mark_read(db, T0 - timedelta(days=2))  # never moves backwards
    assert service.read_through(db) == T0

    with pytest.raises(DBAPIError), db.begin_nested():
        db.execute(text("UPDATE alerts SET title = 'changed' WHERE rule = 'consensus_change'"))
    with pytest.raises(DBAPIError), db.begin_nested():
        db.execute(text("DELETE FROM alerts WHERE rule = 'consensus_change'"))


def test_schedule_entry():
    assert "alerts-scan-XAUUSD" not in build_schedule(False, "twelvedata")
    e = build_schedule(False, "twelvedata", 0, 0, False, False, True)["alerts-scan-XAUUSD"]
    assert e["task"] == "hq.alerts.scan" and e["schedule"] == 60.0
