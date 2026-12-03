"""Environment-based configuration.

The trading mode is validated here so the process refuses to start in any mode
other than research/paper. There is deliberately no broker-execution code path.
"""

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ALLOWED_TRADING_MODES = frozenset({"paper"})


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"

    # Safety: research + paper trading only. Any other value is rejected at startup.
    trading_mode: str = "paper"

    # Auth for the HTTP API. Required for every /api/v1 route except health.
    api_key: SecretStr = Field(default=SecretStr(""))

    database_url: str = "postgresql+psycopg://hq:hq@postgres:5432/hq"
    redis_url: str = "redis://redis:6379/0"

    ollama_base_url: str = "http://host.docker.internal:11434"
    ollama_timeout_seconds: float = 5.0
    ollama_default_model: str = "llama3.1:8b"

    # --- Market data / news providers (Phase 2). Credentials stay server-side. ---
    # OANDA is used for READ-ONLY market data. No order/trade endpoint is ever called.
    oanda_api_token: SecretStr = Field(default=SecretStr(""))
    oanda_account_id: str = ""  # optional; discovered from /v3/accounts when empty
    oanda_environment: Literal["practice", "live"] = "practice"
    fred_api_key: SecretStr = Field(default=SecretStr(""))
    finnhub_api_key: SecretStr = Field(default=SecretStr(""))
    provider_timeout_seconds: float = 15.0

    # Instruments synced from the market data provider (internal symbols).
    market_instruments: list[str] = [
        "XAUUSD",
        "XAGUSD",
        "EURUSD",
        "GBPUSD",
        "USDJPY",
        "AUDUSD",
        "USDCHF",
        "USDCAD",
    ]
    # Enables the beat schedules for data sync. Jobs still skip providers without credentials.
    data_sync_enabled: bool = True

    # Cloud LLMs are disabled unless explicitly enabled and approved (Phase 3).
    cloud_llm_enabled: bool = False

    cors_origins: list[str] = ["http://localhost:3000"]
    display_timezone: str = "Africa/Accra"

    @field_validator("trading_mode")
    @classmethod
    def _paper_only(cls, v: str) -> str:
        v = v.strip().lower()
        if v not in ALLOWED_TRADING_MODES:
            raise ValueError(
                f"TRADING_MODE={v!r} is not permitted. This release supports research and paper trading only."
            )
        return v

    @field_validator("api_key")
    @classmethod
    def _key_strength(cls, v: SecretStr, info) -> SecretStr:
        raw = v.get_secret_value()
        if raw and len(raw) < 24:
            raise ValueError("API_KEY must be at least 24 characters")
        return v


@lru_cache
def get_settings() -> Settings:
    return Settings()
