"""Telegram client and message format, against a local fake of the Bot API (httpx.MockTransport).
Nothing here reaches Telegram; it shows what is sent and how answers are handled."""

import json
from datetime import UTC, datetime

import httpx
import pytest

from app.alerts import telegram as tg

TOKEN = "123456:SECRET-token-value"


def client(handler):
    return tg.TelegramClient(TOKEN, transport=httpx.MockTransport(handler))


def test_send_posts_html_to_the_bot_endpoint():
    seen = {}

    def h(req: httpx.Request):
        seen["url"], seen["body"] = str(req.url), json.loads(req.content)
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 42}})

    assert client(h).send("-1001", "<b>hi</b>").message_id == 42
    assert seen["url"] == f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    assert seen["body"]["chat_id"] == "-1001" and seen["body"]["parse_mode"] == "HTML"
    assert seen["body"]["link_preview_options"] == {"is_disabled": True}


def test_errors_never_contain_the_token():
    def down(req):
        raise httpx.ConnectError(f"cannot connect to {req.url}")

    with pytest.raises(tg.TelegramError) as e:
        client(down).send("1", "x")
    assert TOKEN not in str(e.value) and "could not reach Telegram" in str(e.value)

    def echo(req):
        return httpx.Response(401, json={"ok": False, "description": f"Unauthorized {TOKEN}"})

    with pytest.raises(tg.TelegramError) as e:
        client(echo).send("1", "x")
    assert TOKEN not in str(e.value) and "<token>" in str(e.value) and e.value.permanent


def test_rate_limit_carries_retry_after_and_is_not_permanent():
    def h(req):
        return httpx.Response(
            429, json={"ok": False, "description": "Too Many Requests", "parameters": {"retry_after": 7}}
        )

    with pytest.raises(tg.TelegramError) as e:
        client(h).send("1", "x")
    assert e.value.retry_after == 7 and not e.value.permanent


def test_recent_chats_lists_each_chat_once():
    updates = [
        {
            "update_id": 1,
            "message": {"chat": {"id": 555, "type": "private", "first_name": "Ama", "username": "ama"}},
        },
        {"update_id": 2, "message": {"chat": {"id": 555, "type": "private", "first_name": "Ama"}}},
        {"update_id": 3, "channel_post": {"chat": {"id": -100777, "type": "channel", "title": "Desk"}}},
        {"update_id": 4, "edited_message": {}},
    ]

    def h(req):
        return httpx.Response(200, json={"ok": True, "result": updates})

    chats = client(h).recent_chats()
    assert {c["chat_id"] for c in chats} == {"555", "-100777"}
    assert next(c for c in chats if c["chat_id"] == "-100777")["name"] == "Desk"


def test_format_escapes_html_shows_accra_time_and_links():
    text = tg.format_alert(
        severity="critical",
        rule_label="Invalidated trading hypotheses",
        title="Gold < 3600 & falling",
        body="Close <b>3599</b>",
        occurred_at=datetime(2026, 12, 5, 14, 3, tzinfo=UTC),
        link="/consensus",
        source_url="javascript:alert(1)",
        dashboard_url="http://localhost:3000/",
    )
    assert "🔴 CRITICAL" in text and "Gold &lt; 3600 &amp; falling" in text and "&lt;b&gt;3599" in text
    assert "05 Dec 2026, 14:03 (Accra)" in text  # Accra is UTC+0 all year
    assert 'href="http://localhost:3000/consensus"' in text
    assert "javascript" not in text  # only http(s) source links are included
    assert "Not financial advice" in text


def test_format_stays_within_telegram_limit():
    text = tg.format_alert(
        severity="info",
        rule_label="r",
        title="t" * 1000,
        body="b" * 10_000,
        occurred_at=datetime(2026, 12, 5, tzinfo=UTC),
        link=None,
        source_url=None,
        dashboard_url="",
    )
    assert len(text) <= tg.MAX_TEXT and "Open in dashboard" not in text


@pytest.mark.parametrize(
    "v,ok",
    [
        ("123", True),
        ("-1001234567890", True),
        ("@my_channel", True),
        ("", False),
        ("12a", False),
        ("@ab", False),
        ("1; drop", False),
    ],
)
def test_chat_id_validation(v, ok):
    assert tg.valid_chat_id(v) is ok


def test_client_refuses_an_empty_token():
    with pytest.raises(ValueError):
        tg.TelegramClient("")


def test_logs_never_show_the_token():
    import logging

    from app.core.logging import RedactTelegramToken

    rec = logging.LogRecord(
        "httpx",
        20,
        "",
        0,
        'HTTP Request: POST %s "200"',
        (f"https://api.telegram.org/bot{TOKEN}/sendMessage",),
        None,
    )
    RedactTelegramToken().filter(rec)
    assert TOKEN not in rec.getMessage() and "/bot<token>/sendMessage" in rec.getMessage()
