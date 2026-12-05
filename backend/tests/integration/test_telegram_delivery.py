"""Telegram delivery records against real Postgres, with a local fake of the Bot API. The alerts are
invented; nothing reaches Telegram. Shows filtering, retries, giving up, and the audit rules."""

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app.alerts import channels, service
from app.alerts import telegram as tg
from app.models import AlertDeliveryRow, AlertRow
from tests.integration.test_market_data import db  # noqa: F401

pytestmark = pytest.mark.integration
T0 = datetime(2019, 3, 4, 10, 0, tzinfo=UTC)


class FakeBot:
    def __init__(self):
        self.sent: list[dict] = []
        self.answer = None  # None = ok, else (status, body)

    def __call__(self, req: httpx.Request):
        if req.url.path.endswith("/getMe"):
            return httpx.Response(200, json={"ok": True, "result": {"username": "hq_test_bot"}})
        if self.answer:
            return httpx.Response(self.answer[0], json=self.answer[1])
        self.sent.append(json.loads(req.content))
        return httpx.Response(200, json={"ok": True, "result": {"message_id": len(self.sent)}})


@pytest.fixture
def bot(monkeypatch):
    fake = FakeBot()
    monkeypatch.setattr(channels, "token_set", lambda: True)
    monkeypatch.setattr(
        channels, "make_client", lambda: tg.TelegramClient("1:tok", transport=httpx.MockTransport(fake))
    )
    monkeypatch.setattr(channels, "SEND_GAP_SECONDS", 0)
    return fake


def alert(db, n, severity="warning", rule="price_move", at=T0):  # noqa: F811
    a = AlertRow(
        rule=rule,
        severity=severity,
        instrument="XAUUSD",
        title=f"test alert {n}",
        body="b",
        link="/gold",
        occurred_at=at,
        dedupe_key=f"tg-test-{n}-{at.isoformat()}",
        payload={},
        created_at=at,
    )
    db.add(a)
    db.flush()
    return a


def deliveries(db, a):  # noqa: F811
    return db.scalars(select(AlertDeliveryRow).where(AlertDeliveryRow.alert_id == a.id)).all()


def test_nothing_is_sent_until_switched_on_with_a_chat(db, bot):  # noqa: F811
    db.execute(text("DELETE FROM app_settings WHERE key=:k"), {"k": channels.CHANNELS_KEY})
    a = alert(db, 1)
    assert channels.deliver(db, [a], T0) == {"dashboard": 1}
    assert bot.sent == [] and deliveries(db, a) == []
    with pytest.raises(ValueError, match="choose a chat"):
        channels.update_telegram(db, {"enabled": True}, T0)
    with pytest.raises(ValueError, match="chat_id must be"):
        channels.update_telegram(db, {"chat_id": "12; drop"}, T0)
    with pytest.raises(ValueError, match="unknown setting"):
        channels.update_telegram(db, {"token": "x"}, T0)


def test_filters_send_and_record(db, bot):  # noqa: F811
    channels.update_telegram(
        db,
        {
            "chat_id": "555",
            "chat_name": "Me",
            "enabled": True,
            "min_severity": "warning",
            "rules": ["price_move", "invalidated"],
        },
        T0,
    )
    keep, low, other = alert(db, 2), alert(db, 3, severity="info"), alert(db, 4, rule="breaking_news")
    out = channels.deliver(db, [keep, low, other], T0)
    assert out["telegram"] == 1 and len(bot.sent) == 1
    assert bot.sent[0]["chat_id"] == "555" and "test alert 2" in bot.sent[0]["text"]
    [d] = deliveries(db, keep)
    assert d.status == "sent" and d.message_id == 1 and d.attempts == 1 and d.sent_at == T0
    assert deliveries(db, low) == [] and deliveries(db, other) == []
    # The same alert is never queued twice.
    channels.deliver(db, [keep], T0 + timedelta(minutes=1))
    assert len(bot.sent) == 1
    assert service.feed(db, 500)["items"] and channels.statuses(db, [keep.id]) == {
        str(keep.id): {"telegram": "sent"}
    }
    # A sent delivery is final and none can be deleted.
    with pytest.raises(DBAPIError, match="finished alert delivery"), db.begin_nested():
        db.execute(text("UPDATE alert_deliveries SET status='failed' WHERE id=:i"), {"i": d.id})
    with pytest.raises(DBAPIError, match="cannot be deleted"), db.begin_nested():
        db.execute(text("DELETE FROM alert_deliveries WHERE id=:i"), {"i": d.id})


def test_temporary_failures_retry_with_backoff_then_succeed(db, bot):  # noqa: F811
    channels.update_telegram(db, {"chat_id": "555", "enabled": True, "min_severity": "info"}, T0)
    a = alert(db, 5)
    bot.answer = (429, {"ok": False, "description": "Too Many Requests", "parameters": {"retry_after": 120}})
    channels.deliver(db, [a], T0)
    [d] = deliveries(db, a)
    assert d.status == "failed" and d.next_attempt_at == T0 + timedelta(seconds=120)
    bot.answer = None
    channels.deliver(db, [], T0 + timedelta(seconds=60))  # not due yet
    assert bot.sent == []
    channels.deliver(db, [], T0 + timedelta(seconds=121))
    db.refresh(d)
    assert d.status == "sent" and d.attempts == 2 and len(bot.sent) == 1


def test_permanent_errors_and_old_alerts_are_given_up(db, bot):  # noqa: F811
    channels.update_telegram(db, {"chat_id": "555", "enabled": True, "min_severity": "info"}, T0)
    a = alert(db, 6)
    bot.answer = (403, {"ok": False, "description": "Forbidden: bot was blocked by the user"})
    channels.deliver(db, [a], T0)
    [d] = deliveries(db, a)
    assert d.status == "gave_up" and "blocked" in d.last_error
    ov = channels.telegram_overview(db, T0)
    assert ov["last_error"]["error"].startswith("Forbidden") and ov["last_24h"]["gave_up"] >= 1
    assert "1:tok" not in json.dumps(ov)

    bot.answer = (500, {"ok": False, "description": "Internal"})
    b = alert(db, 7)
    channels.deliver(db, [b], T0)
    channels.deliver(db, [], T0 + timedelta(hours=7))
    [d] = deliveries(db, b)
    assert d.status == "gave_up" and "6 hours" in d.last_error


def test_switching_off_abandons_what_is_waiting(db, bot):  # noqa: F811
    channels.update_telegram(db, {"chat_id": "555", "enabled": True, "min_severity": "info"}, T0)
    bot.answer = (500, {"ok": False, "description": "Internal"})
    a = alert(db, 8)
    channels.deliver(db, [a], T0)
    channels.update_telegram(db, {"enabled": False}, T0)
    [d] = deliveries(db, a)
    db.refresh(d)
    assert d.status == "gave_up" and "switched off" in d.last_error


def test_test_message_and_cooldown(db, bot):  # noqa: F811
    db.execute(text("DELETE FROM app_settings WHERE key=:k"), {"k": channels.TEST_KEY})
    channels.update_telegram(db, {"chat_id": "555"}, T0)
    res = channels.send_test(db, T0)
    assert res["ok"] and res["bot"] == "hq_test_bot" and "Test message" in bot.sent[-1]["text"]
    with pytest.raises(PermissionError):
        channels.send_test(db, T0 + timedelta(seconds=10))
    bot.answer = (400, {"ok": False, "description": "Bad Request: chat not found"})
    res = channels.send_test(db, T0 + timedelta(seconds=31))
    assert res == res | {"ok": False, "error": "Bad Request: chat not found"}
    assert channels.telegram_overview(db, T0)["last_test"]["ok"] is False
