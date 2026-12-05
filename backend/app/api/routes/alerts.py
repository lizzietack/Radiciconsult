"""Alerts: the feed, marking them read, and the rule settings."""

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.alerts import channels, rules, service
from app.core.config import get_settings
from app.db.session import get_db

router = APIRouter(prefix="/alerts", tags=["alerts"])
DbDep = Annotated[Session, Depends(get_db)]


@router.get("")
def feed(db: DbDep, limit: Annotated[int, Query(ge=1, le=500)] = 50, rule: str | None = None) -> dict:
    if rule and rule not in rules.RULES:
        raise HTTPException(404, f"unknown rule {rule!r}")
    return service.feed(db, limit, rule) | {"enabled": get_settings().alerts_enabled}


@router.post("/read")
def mark_read(db: DbDep, body: Annotated[dict | None, Body()] = None) -> dict:
    through = None
    if body and body.get("through"):
        try:
            through = datetime.fromisoformat(str(body["through"]))
        except ValueError as e:
            raise HTTPException(422, "through must be an ISO 8601 time") from e
        if through.tzinfo is None:
            raise HTTPException(422, "through must include a time zone")
    return {"read_through": service.mark_read(db, through).isoformat()}


@router.get("/rules")
def list_rules(db: DbDep) -> dict:
    return {
        "rules": rules.describe(db),
        "channels": channels.describe(db),
        "enabled": get_settings().alerts_enabled,
    }


@router.put("/rules/{key}")
def update_rule(key: str, db: DbDep, body: Annotated[dict[str, Any], Body()]) -> dict:
    try:
        return {"key": key, "settings": rules.update(db, key, body)}
    except KeyError as e:
        raise HTTPException(404, f"unknown rule {key!r}") from e
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


@router.get("/channels/telegram")
def telegram_overview(db: DbDep) -> dict:
    return channels.telegram_overview(db)


@router.put("/channels/telegram")
def update_telegram(db: DbDep, body: Annotated[dict[str, Any], Body()]) -> dict:
    try:
        channels.update_telegram(db, body)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    return channels.telegram_overview(db)


@router.post("/channels/telegram/test")
def telegram_test(db: DbDep) -> dict:
    """Sends one real message. Allowed once every 30 seconds."""
    try:
        return channels.send_test(db)
    except PermissionError as e:
        raise HTTPException(429, str(e)) from e
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


@router.post("/channels/telegram/chats")
def telegram_chats() -> dict:
    """Asks Telegram which chats messaged the bot recently (POST: it calls Telegram, so not a plain read)."""
    try:
        return channels.find_chats()
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
