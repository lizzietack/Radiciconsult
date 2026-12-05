"""Telegram delivery through the Bot API (https://core.telegram.org/bots/api).

The bot token is a secret: it comes only from TELEGRAM_BOT_TOKEN in .env, is never stored in the
database or returned by the API, and is scrubbed from every error message before it is stored or shown.
The chat to send to is not a secret; it is chosen on the Alerts page and kept in app_settings.
"""

import html
import re
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx

API_BASE = "https://api.telegram.org"
TIMEOUT = 10.0
MAX_TEXT = 4096  # Telegram's limit for one message
ACCRA = ZoneInfo("Africa/Accra")
CHAT_ID = re.compile(r"^(-?\d{1,20}|@[A-Za-z][A-Za-z0-9_]{4,31})$")
SEVERITY_MARK = {"critical": "🔴 CRITICAL", "warning": "🟠 WARNING", "info": "🔵 INFO"}
FOOTER = "Research and paper trading only. Not financial advice."


class TelegramError(Exception):
    """A failed call. `retry_after` is set when Telegram asked us to slow down."""

    def __init__(self, message: str, retry_after: int | None = None, permanent: bool = False):
        super().__init__(message)
        self.retry_after = retry_after
        self.permanent = permanent


@dataclass
class Sent:
    message_id: int | None


class TelegramClient:
    def __init__(self, token: str, transport: httpx.BaseTransport | None = None, base: str = API_BASE):
        if not token:
            raise ValueError("TELEGRAM_BOT_TOKEN is not set")
        self._token = token
        self._base = base.rstrip("/")
        self._transport = transport

    def _scrub(self, text: str) -> str:
        return text.replace(self._token, "<token>") if self._token else text

    def _call(self, method: str, payload: dict) -> dict:
        url = f"{self._base}/bot{self._token}/{method}"
        try:
            with httpx.Client(timeout=TIMEOUT, transport=self._transport) as c:
                r = c.post(url, json=payload)
        except httpx.HTTPError as e:  # the URL holds the token, so never pass the raw message on
            raise TelegramError(self._scrub(f"could not reach Telegram ({type(e).__name__})")) from None
        try:
            body = r.json()
        except ValueError:
            raise TelegramError(f"Telegram answered HTTP {r.status_code} without JSON") from None
        if not body.get("ok"):
            desc = self._scrub(str(body.get("description") or f"HTTP {r.status_code}"))[:300]
            retry = (body.get("parameters") or {}).get("retry_after")
            # 400/401/403/404 will not get better by retrying (bad token, unknown chat, bot blocked).
            permanent = r.status_code in (400, 401, 403, 404)
            raise TelegramError(desc, retry_after=int(retry) if retry else None, permanent=permanent)
        return body.get("result")

    def me(self) -> dict:
        return self._call("getMe", {})

    def send(self, chat_id: str, text: str) -> Sent:
        res = self._call(
            "sendMessage",
            {
                "chat_id": chat_id,
                "text": text[:MAX_TEXT],
                "parse_mode": "HTML",
                "link_preview_options": {"is_disabled": True},
            },
        )
        return Sent(res.get("message_id") if isinstance(res, dict) else None)

    def recent_chats(self) -> list[dict]:
        """Chats that recently messaged the bot (from getUpdates; Telegram keeps them about 24 hours)."""
        updates = self._call("getUpdates", {"timeout": 0, "allowed_updates": ["message", "channel_post"]})
        chats: dict[str, dict] = {}
        for u in updates or []:
            msg = u.get("message") or u.get("channel_post") or {}
            chat = msg.get("chat") or {}
            if "id" not in chat:
                continue
            name = chat.get("title") or " ".join(
                x for x in (chat.get("first_name"), chat.get("last_name")) if x
            )
            if chat.get("username"):
                name = f"{name} (@{chat['username']})".strip()
            chats[str(chat["id"])] = {"chat_id": str(chat["id"]), "type": chat.get("type"), "name": name}
        return list(chats.values())


def valid_chat_id(v: str) -> bool:
    return bool(CHAT_ID.match(v or ""))


def format_alert(
    *,
    severity: str,
    rule_label: str,
    title: str,
    body: str,
    occurred_at: datetime,
    link: str | None,
    source_url: str | None,
    dashboard_url: str,
) -> str:
    e = html.escape
    title, body = title[:300], (body[:3000] + "…" if len(body) > 3000 else body)  # stays under MAX_TEXT
    when = occurred_at.astimezone(ACCRA).strftime("%d %b %Y, %H:%M")
    lines = [
        f"<b>{SEVERITY_MARK.get(severity, severity.upper())}</b> · {e(rule_label)}",
        f"<b>{e(title)}</b>",
    ]
    if body:
        lines.append(e(body))
    lines.append(f"\n🕒 {when} (Accra)")
    links = []
    if link and dashboard_url:
        links.append(f'<a href="{e(dashboard_url.rstrip("/") + link, quote=True)}">Open in dashboard</a>')
    if source_url and source_url.startswith(("https://", "http://")):
        links.append(f'<a href="{e(source_url, quote=True)}">Source</a>')
    if links:
        lines.append(" · ".join(links))
    lines.append(f"<i>{FOOTER}</i>")
    return "\n".join(lines)
