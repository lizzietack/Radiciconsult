"""Where alerts are delivered: the dashboard (always) and Telegram (when set up and switched on).

The dashboard channel is the stored alert itself: the bell and the Alerts page read the alerts table.
Telegram gets one alert_deliveries row per alert it should receive, so every send, failure and retry is
on record. A failing channel never blocks the stored alert or the other channels. Credentials come only
from .env (TELEGRAM_BOT_TOKEN); the chat and the filters are dashboard settings in app_settings.
"""

import logging
import time
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.alerts import rules, telegram
from app.core.config import get_settings
from app.models import AlertDeliveryRow, AlertRow, AppSetting

log = logging.getLogger("app.alerts")

CHANNELS_KEY = "alerts.channels"
TEST_KEY = "alerts.telegram_test"
SEVERITY_RANK = {s: i for i, s in enumerate(rules.SEVERITIES)}
TELEGRAM_DEFAULTS: dict[str, Any] = {
    "enabled": False,
    "chat_id": "",
    "chat_name": "",
    "min_severity": "warning",
    "rules": list(rules.RULES),
}
MAX_ATTEMPTS = 5
MAX_AGE = timedelta(hours=6)  # an alert this old is no longer worth a phone notification
BATCH = 20  # most sends per scan; the rest wait for the next minute
SEND_GAP_SECONDS = 1.0  # Telegram allows about one message a second to one chat
TEST_COOLDOWN = timedelta(seconds=30)
PLANNED = [{"name": "email", "label": "Email", "status": "not built"}]


def make_client() -> telegram.TelegramClient:
    return telegram.TelegramClient(get_settings().telegram_bot_token.get_secret_value())


def token_set() -> bool:
    return bool(get_settings().telegram_bot_token.get_secret_value())


# --- settings ---------------------------------------------------------------------------------------


def _stored(db: Session) -> dict:
    row = db.get(AppSetting, CHANNELS_KEY)
    return dict(row.value) if row and isinstance(row.value, dict) else {}


def telegram_config(db: Session) -> dict:
    s = _stored(db).get("telegram") or {}
    cfg = TELEGRAM_DEFAULTS | {k: v for k, v in s.items() if k in TELEGRAM_DEFAULTS}
    if not cfg["chat_id"] and get_settings().telegram_chat_id:
        cfg["chat_id"] = get_settings().telegram_chat_id.strip()
        cfg["chat_name"] = cfg["chat_name"] or "from TELEGRAM_CHAT_ID in .env"
    cfg["rules"] = [r for r in cfg["rules"] if r in rules.RULES]
    return cfg


def telegram_ready(cfg: dict) -> bool:
    return token_set() and bool(cfg["chat_id"]) and bool(cfg["enabled"])


def update_telegram(db: Session, patch: dict, now: datetime | None = None) -> dict:
    """Validate and store a change to the Telegram settings; returns the new settings."""
    now = now or datetime.now(UTC)
    unknown = set(patch) - {"enabled", "chat_id", "chat_name", "min_severity", "rules"}
    if unknown:
        raise ValueError(f"unknown setting {min(unknown)!r}")
    clean: dict[str, Any] = {}
    if "chat_id" in patch:
        v = str(patch["chat_id"] or "").strip()
        if v and not telegram.valid_chat_id(v):
            raise ValueError("chat_id must be a number (e.g. 123456789 or -100123...) or @channelname")
        clean["chat_id"] = v
        clean["chat_name"] = str(patch.get("chat_name") or "")[:80]
    elif "chat_name" in patch:
        raise ValueError("chat_name can only be set together with chat_id")
    if "min_severity" in patch:
        if patch["min_severity"] not in rules.SEVERITIES:
            raise ValueError(f"min_severity must be one of {', '.join(rules.SEVERITIES)}")
        clean["min_severity"] = patch["min_severity"]
    if "rules" in patch:
        v = patch["rules"]
        if not isinstance(v, list) or not v or any(r not in rules.RULES for r in v):
            raise ValueError("rules must be a non-empty list of alert rule keys")
        clean["rules"] = [r for r in rules.RULES if r in v]
    if "enabled" in patch:
        if not isinstance(patch["enabled"], bool):
            raise ValueError("enabled must be true or false")
        clean["enabled"] = patch["enabled"]
    new = telegram_config(db) | clean
    if new["enabled"]:
        if not token_set():
            raise ValueError("set TELEGRAM_BOT_TOKEN in .env and restart before switching Telegram on")
        if not new["chat_id"]:
            raise ValueError("choose a chat before switching Telegram on")
    stored = _stored(db)
    stored["telegram"] = {k: new[k] for k in TELEGRAM_DEFAULTS}
    row = db.get(AppSetting, CHANNELS_KEY)
    if row is None:
        db.add(AppSetting(key=CHANNELS_KEY, value=stored))
    else:
        row.value = stored
    if not new["enabled"]:  # nothing waiting goes out later by surprise
        _abandon_waiting(db, "Telegram was switched off before this was sent", now)
    db.commit()
    return telegram_config(db)


def _abandon_waiting(db: Session, why: str, now: datetime) -> None:
    db.execute(
        update(AlertDeliveryRow)
        .where(AlertDeliveryRow.channel == "telegram", AlertDeliveryRow.status.in_(("pending", "failed")))
        .values(status="gave_up", last_error=why, next_attempt_at=None, last_attempt_at=now)
    )


# --- delivery ---------------------------------------------------------------------------------------


def wants(cfg: dict, alert: AlertRow) -> bool:
    return alert.rule in cfg["rules"] and SEVERITY_RANK.get(alert.severity, 0) >= SEVERITY_RANK.get(
        cfg["min_severity"], 0
    )


def deliver(db: Session, alerts: list[AlertRow], now: datetime | None = None) -> dict[str, int]:
    """Queue the new alerts for Telegram (if on and they pass its filters), then send what is due."""
    now = now or datetime.now(UTC)
    out = {"dashboard": len(alerts)}
    cfg = telegram_config(db)
    if not telegram_ready(cfg):
        return out
    for a in alerts:
        if wants(cfg, a):
            db.execute(
                insert(AlertDeliveryRow)
                .values(alert_id=a.id, channel="telegram", status="pending", attempts=0, created_at=now)
                .on_conflict_do_nothing(index_elements=["alert_id", "channel"])
            )
    db.commit()
    out["telegram"] = send_due(db, cfg, now)
    return out


def send_due(db: Session, cfg: dict, now: datetime) -> int:
    """Send the Telegram deliveries that are due (new ones and retries). Returns how many were sent."""
    stale = (
        update(AlertDeliveryRow)
        .where(
            AlertDeliveryRow.channel == "telegram",
            AlertDeliveryRow.status.in_(("pending", "failed")),
            AlertDeliveryRow.created_at < now - MAX_AGE,
        )
        .values(
            status="gave_up", last_error="not sent within 6 hours; no longer timely", next_attempt_at=None
        )
    )
    db.execute(stale)
    db.commit()
    due = db.execute(
        select(AlertDeliveryRow, AlertRow)
        .join(AlertRow, AlertRow.id == AlertDeliveryRow.alert_id)
        .where(
            AlertDeliveryRow.channel == "telegram",
            AlertDeliveryRow.status.in_(("pending", "failed")),
            (AlertDeliveryRow.next_attempt_at.is_(None)) | (AlertDeliveryRow.next_attempt_at <= now),
        )
        .order_by(AlertDeliveryRow.created_at, AlertRow.occurred_at)
        .limit(BATCH)
    ).all()
    if not due:
        return 0
    try:
        client = make_client()
    except ValueError:
        return 0
    base = get_settings().dashboard_public_url
    sent = 0
    for i, (d, a) in enumerate(due):
        if i:
            time.sleep(SEND_GAP_SECONDS)
        text = telegram.format_alert(
            severity=a.severity,
            rule_label=rules.RULES[a.rule].label if a.rule in rules.RULES else a.rule,
            title=a.title,
            body=a.body,
            occurred_at=a.occurred_at,
            link=a.link,
            source_url=a.payload.get("url") if isinstance(a.payload, dict) else None,
            dashboard_url=base,
        )
        d.attempts += 1
        d.last_attempt_at = now
        try:
            res = client.send(cfg["chat_id"], text)
        except telegram.TelegramError as e:
            d.last_error = str(e)
            if e.permanent or d.attempts >= MAX_ATTEMPTS:
                d.status, d.next_attempt_at = "gave_up", None
            else:
                wait = max(e.retry_after or 0, 60 * 2 ** (d.attempts - 1))
                d.status, d.next_attempt_at = "failed", now + timedelta(seconds=wait)
            log.warning("telegram delivery failed", extra={"alert_id": str(a.id), "error": d.last_error})
            db.commit()
            if e.retry_after:  # rate limited: leave the rest for a later scan
                break
            continue
        d.status, d.sent_at, d.message_id, d.next_attempt_at = "sent", now, res.message_id, None
        db.commit()
        sent += 1
    return sent


def statuses(db: Session, alert_ids: list) -> dict[str, dict[str, str]]:
    """{alert_id: {channel: status}} for the alerts shown in the feed."""
    if not alert_ids:
        return {}
    out: dict[str, dict[str, str]] = {}
    rows = db.execute(
        select(AlertDeliveryRow.alert_id, AlertDeliveryRow.channel, AlertDeliveryRow.status).where(
            AlertDeliveryRow.alert_id.in_(alert_ids)
        )
    ).all()
    for aid, ch, st in rows:
        out.setdefault(str(aid), {})[ch] = st
    return out


# --- test message and chat discovery ------------------------------------------------------------------


def last_test(db: Session) -> dict | None:
    row = db.get(AppSetting, TEST_KEY)
    return dict(row.value) if row and isinstance(row.value, dict) else None


def send_test(db: Session, now: datetime | None = None) -> dict:
    """Send one test message to the chosen chat. Allowed once every 30 seconds."""
    now = now or datetime.now(UTC)
    if not token_set():
        raise ValueError("TELEGRAM_BOT_TOKEN is not set in .env")
    cfg = telegram_config(db)
    if not cfg["chat_id"]:
        raise ValueError("choose a chat first")
    prev = last_test(db)
    if prev and now - datetime.fromisoformat(prev["at"]) < TEST_COOLDOWN:
        raise PermissionError("a test message was sent less than 30 seconds ago")
    result: dict[str, Any] = {"at": now.isoformat(), "chat_id": cfg["chat_id"]}
    try:
        client = make_client()
        me = client.me()
        client.send(
            cfg["chat_id"],
            "✅ <b>Test message from Trading Intelligence HQ</b>\n"
            "Alerts will arrive in this chat when Telegram is switched on.\n"
            f"<i>{telegram.FOOTER}</i>",
        )
        result |= {"ok": True, "bot": me.get("username")}
    except telegram.TelegramError as e:
        result |= {"ok": False, "error": str(e)}
    row = db.get(AppSetting, TEST_KEY)
    if row is None:
        db.add(AppSetting(key=TEST_KEY, value=result))
    else:
        row.value = result
    db.commit()
    return result


def find_chats() -> dict:
    """The bot's username and the chats that messaged it recently, to choose from on the Alerts page."""
    if not token_set():
        raise ValueError("TELEGRAM_BOT_TOKEN is not set in .env")
    client = make_client()
    try:
        me = client.me()
        return {"bot": me.get("username"), "chats": client.recent_chats()}
    except telegram.TelegramError as e:
        return {"bot": None, "chats": [], "error": str(e)}


# --- overview ---------------------------------------------------------------------------------------


def telegram_overview(db: Session, now: datetime | None = None) -> dict:
    now = now or datetime.now(UTC)
    cfg = telegram_config(db)
    day = now - timedelta(hours=24)
    counts = dict(
        db.execute(
            select(AlertDeliveryRow.status, func.count())
            .where(AlertDeliveryRow.channel == "telegram", AlertDeliveryRow.created_at >= day)
            .group_by(AlertDeliveryRow.status)
        ).all()
    )
    last_sent = db.scalar(
        select(func.max(AlertDeliveryRow.sent_at)).where(AlertDeliveryRow.channel == "telegram")
    )
    last_err = db.execute(
        select(AlertDeliveryRow.last_error, AlertDeliveryRow.last_attempt_at)
        .where(AlertDeliveryRow.channel == "telegram", AlertDeliveryRow.status.in_(("failed", "gave_up")))
        .order_by(AlertDeliveryRow.last_attempt_at.desc().nullslast())
        .limit(1)
    ).first()
    return {
        "token_set": token_set(),
        "settings": cfg,
        "active": telegram_ready(cfg),
        "last_24h": {k: int(counts.get(k, 0)) for k in ("sent", "pending", "failed", "gave_up")},
        "last_sent_at": last_sent.isoformat() if last_sent else None,
        "last_error": {"error": last_err[0], "at": last_err[1].isoformat() if last_err[1] else None}
        if last_err
        else None,
        "last_test": last_test(db),
        "severities": list(rules.SEVERITIES),
        "rules": [{"key": r.key, "label": r.label} for r in rules.RULES.values()],
    }


def describe(db: Session) -> list[dict]:
    cfg = telegram_config(db)
    tg = "active" if telegram_ready(cfg) else ("off" if token_set() else "not set up")
    return [
        {"name": "dashboard", "label": "Dashboard (bell and Alerts page)", "status": "active"},
        {"name": "telegram", "label": "Telegram", "status": tg},
        *PLANNED,
    ]
