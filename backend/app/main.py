import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import health, system
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.core.security import require_api_key

log = logging.getLogger("app")


@asynccontextmanager
async def lifespan(_: FastAPI):
    s = get_settings()  # raises on invalid TRADING_MODE -> process exits
    log.info("startup", extra={"trading_mode": s.trading_mode, "env": s.app_env})
    if not s.api_key.get_secret_value():
        log.warning("API_KEY is not set: all /api/v1 routes will return 503 until configured")
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)
    app = FastAPI(title="AI Trading Intelligence HQ", version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["X-API-Key", "Content-Type"],
    )
    app.include_router(health.router)
    app.include_router(system.router, prefix="/api/v1", dependencies=[Depends(require_api_key)])
    return app


app = create_app()
