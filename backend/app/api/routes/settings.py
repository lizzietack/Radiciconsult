"""Settings: the runtime-editable values (with their .env defaults and change history), plus a read-only view
of the configuration that needs .env and a restart. Secrets are never returned, only whether they are set."""

from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core import runtime
from app.core.config import get_settings
from app.db.session import get_db

router = APIRouter(prefix="/settings", tags=["settings"])
DbDep = Annotated[Session, Depends(get_db)]


def _fixed() -> dict:
    s = get_settings()

    def is_set(secret) -> bool:
        return bool(secret.get_secret_value())

    return {
        "safety": {
            "trading_mode": s.trading_mode,
            "broker_execution": "not available in this release",
        },
        "data": {
            "market_data_provider": s.market_data_provider,
            "data_sync_enabled": s.data_sync_enabled,
            "twelvedata_symbols": s.twelvedata_symbols,
            "keys_set": {
                "twelvedata": is_set(s.twelvedata_api_key),
                "oanda": is_set(s.oanda_api_token),
                "fred": is_set(s.fred_api_key),
                "finnhub": is_set(s.finnhub_api_key),
                "anthropic": is_set(s.anthropic_api_key),
                "openai": is_set(s.openai_api_key),
            },
        },
        "models": {
            "claude_judge_enabled": s.claude_judge_enabled,
            "claude_judge_model": s.claude_judge_model,
            "claude_judge_effort": s.claude_judge_effort,
            "analyst_team_enabled": s.analyst_team_enabled,
            "analyst_model": s.analyst_model,
            "strategist_model": s.strategist_model,
            "role_models": s.role_models,
            "llm_fallback_models": s.llm_fallback_models,
            "cloud_llm_enabled": s.cloud_llm_enabled,
            "openai_model": s.openai_model,
            "ollama_base_url": s.ollama_base_url,
        },
        "schedules": {
            "analysis_interval_minutes": s.analysis_interval_minutes if s.analyst_team_enabled else 0,
            "claude_judge_interval_minutes": s.claude_judge_interval_minutes,
            "paper_trading_enabled": s.paper_trading_enabled,
            "prediction_scoring_enabled": s.prediction_scoring_enabled,
            "alerts_enabled": s.alerts_enabled,
            "display_timezone": s.display_timezone,
        },
        "paper_account": {
            "starting_balance": s.paper_starting_balance,
            "min_qty_oz": s.paper_min_qty_oz,
        },
    }


@router.get("")
def read(db: DbDep) -> dict:
    runtime.sync(force=True)
    return {
        "groups": [
            {
                "key": g,
                "label": label,
                "items": [runtime.item(k) for k, sp in runtime.EDITABLE.items() if sp.group == g],
            }
            for g, label in runtime.GROUPS.items()
        ],
        "fixed": _fixed(),
        "history": runtime.history(db),
    }


@router.put("/{key}")
def update(key: str, db: DbDep, body: Annotated[dict[str, Any], Body()]) -> dict:
    reset = body.get("reset") is True
    if not reset and "value" not in body:
        raise HTTPException(422, 'send {"value": ...} or {"reset": true}')
    try:
        return runtime.change(db, key, body.get("value"), reset=reset)
    except KeyError as e:
        raise HTTPException(404, f"{key!r} cannot be changed from the dashboard") from e
    except ValueError as e:
        raise HTTPException(422, f"{runtime.EDITABLE[key].label} {e}") from e
