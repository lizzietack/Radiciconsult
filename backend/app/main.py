import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import (
    alerts,
    analysis,
    backtests,
    health,
    judge,
    market,
    markets,
    paper,
    predictions,
    system,
)
from app.api.routes import settings as settings_routes
from app.core import runtime
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.core.security import require_api_key

log = logging.getLogger("app")


@asynccontextmanager
async def lifespan(_: FastAPI):
    s = get_settings()  # raises on invalid TRADING_MODE -> process exits
    log.info(
        "startup",
        extra={
            "trading_mode": s.trading_mode,
            "env": s.app_env,
            "market_data_provider": s.market_data_provider,
        },
    )
    if not s.api_key.get_secret_value():
        log.warning("API_KEY is not set: all /api/v1 routes will return 503 until configured")
    missing = [
        n
        for n, v in (
            (
                ("TWELVEDATA_API_KEY", s.twelvedata_api_key)
                if s.market_data_provider == "twelvedata"
                else ("OANDA_API_TOKEN", s.oanda_api_token)
            ),
            ("FRED_API_KEY", s.fred_api_key),
            ("FINNHUB_API_KEY", s.finnhub_api_key),
        )
        if not v.get_secret_value()
    ]
    if missing:
        log.warning(
            "data providers not configured; their data will be unavailable", extra={"missing": missing}
        )
    yield


def _sync_runtime_settings() -> None:
    """Apply settings changed from the dashboard (at most every few seconds; never fails a request)."""
    runtime.sync()


API_DEPS = [Depends(require_api_key), Depends(_sync_runtime_settings)]


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)
    app = FastAPI(title="AI Trading Intelligence HQ", version="0.13.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["X-API-Key", "Content-Type"],
    )
    app.include_router(health.router)
    app.include_router(system.router, prefix="/api/v1", dependencies=API_DEPS)
    app.include_router(market.router, prefix="/api/v1", dependencies=API_DEPS)
    app.include_router(judge.router, prefix="/api/v1", dependencies=API_DEPS)
    app.include_router(analysis.api, prefix="/api/v1", dependencies=API_DEPS)
    app.include_router(paper.router, prefix="/api/v1", dependencies=API_DEPS)
    app.include_router(predictions.router, prefix="/api/v1", dependencies=API_DEPS)
    app.include_router(alerts.router, prefix="/api/v1", dependencies=API_DEPS)
    app.include_router(settings_routes.router, prefix="/api/v1", dependencies=API_DEPS)
    app.include_router(backtests.router, prefix="/api/v1", dependencies=API_DEPS)
    app.include_router(markets.router, prefix="/api/v1", dependencies=API_DEPS)
    return app


app = create_app()
