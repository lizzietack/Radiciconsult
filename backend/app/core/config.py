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
    ollama_default_model: str = "mistral-nemo:latest"

    # --- Market data / news providers (Phase 2). Credentials stay server-side. ---
    # Primary source of prices and candles. Twelve Data is the default; OANDA v20 remains supported.
    market_data_provider: Literal["twelvedata", "oanda"] = "twelvedata"
    twelvedata_api_key: SecretStr = Field(default=SecretStr(""))
    # Each symbol per request costs 1 credit, so the default syncs gold only (free plan: 8/min, 800/day).
    twelvedata_symbols: list[str] = ["XAUUSD"]
    twelvedata_credits_per_minute: int = 8
    twelvedata_credits_per_day: int = 800
    # Max quote age before a snapshot treats it as stale while the market is open. 0 = provider default
    # (90 s for OANDA's 15 s polling; 420 s for Twelve Data's 5-minute polling).
    quote_max_age_seconds: int = 0
    # OANDA is used for READ-ONLY market data. No order/trade endpoint is ever called.
    oanda_api_token: SecretStr = Field(default=SecretStr(""))
    oanda_account_id: str = ""  # optional; discovered from /v3/accounts when empty
    oanda_environment: Literal["practice", "live"] = "practice"
    fred_api_key: SecretStr = Field(default=SecretStr(""))
    finnhub_api_key: SecretStr = Field(default=SecretStr(""))
    provider_timeout_seconds: float = 15.0
    # Forex prices from MetaTrader 5 through the bridge on the host PC (bridge/mt5_bridge.py). Read-only.
    mt5_bridge_url: str = "http://host.docker.internal:8765"
    mt5_bridge_token: SecretStr = Field(default=SecretStr(""))
    # Broker symbol names when they differ and cannot be found automatically, e.g. {"EURUSD": "EURUSD.pro"}
    mt5_symbols: dict[str, str] = {}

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

    # Cloud LLMs for analyst roles are off unless enabled here AND approved in the model registry.
    # (The final judge is Claude regardless; see below.)
    cloud_llm_enabled: bool = False

    # --- AI analyst team (Phase 3). Models are ids from the registry file (app/llm/models.yaml). ---
    analyst_team_enabled: bool = True
    model_registry_file: str = ""  # empty = the bundled app/llm/models.yaml
    analyst_model: str = "local-default"  # every analyst role, unless overridden in role_models
    strategist_model: str = "local-default"  # disagreement resolution; may be a cloud model
    role_models: dict[str, str] = {}  # e.g. {"technical": "local-llama3.1-8b"}
    llm_fallback_models: list[str] = []  # tried in order when the assigned model fails
    llm_local_timeout_seconds: float = 600.0  # one local generation; CPU-only machines are slow
    llm_cloud_timeout_seconds: float = 180.0
    ollama_num_ctx: int = 8192
    llm_max_output_tokens: int = 1200  # per reply; reports are short JSON, and each token costs time
    ollama_keep_alive: str = "10m"
    # A whole team run stops starting new roles after this many minutes (the rest are withdrawn).
    analysis_max_minutes: int = 90
    analysis_interval_minutes: int = 60  # scheduled run (analysts + Claude's verdict); 0 = on demand

    # --- Paper trading (Phase 6). Simulated only: there is no broker code path. ---
    # Prediction accountability (Phase 7): judgements checked against the market at the end of their horizon.
    prediction_scoring_enabled: bool = True
    alerts_enabled: bool = True  # scan the alert rules every minute (stored data only)
    # Telegram delivery. The token is a secret (.env only); the chat and filters are set on the Alerts page.
    telegram_bot_token: SecretStr = Field(default=SecretStr(""))
    # Optional: the chat to use until one is chosen on the Alerts page.
    telegram_chat_id: str = ""
    # Where the dashboard is opened, for the "Open in dashboard" link in messages. Empty = no link.
    dashboard_public_url: str = "http://localhost:3000"
    prediction_settle_minutes: int = 20  # wait after the horizon ends, so the closing bars have been synced
    prediction_wait_hours: int = 6  # then mark a judgement unscorable if no price is stored near its end
    prediction_min_outcomes: int = (
        20  # scored views an analyst needs before its record changes its vote weight
    )
    paper_trading_enabled: bool = True
    paper_starting_balance: float = 10_000.0  # USD, used when the account is first created
    # Execution assumptions. Twelve Data gives last prices only, so the spread is an assumption unless a
    # quote carries a real bid/ask (then the real one is used).
    paper_spread_usd: float = 0.35  # full bid/ask spread per oz
    paper_slippage_usd: float = 0.10  # per oz, on every market and stop fill (against you)
    paper_commission_per_oz: float = 0.0  # per oz, each side
    paper_swap_long_per_oz: float = 0.40  # USD cost per oz per night held long (17:00 New York rollover)
    paper_swap_short_per_oz: float = 0.10  # cost per night held short; Wednesday counts 3 nights
    paper_latency_seconds: float = 2.0  # an order fills at the first price seen at least this long after it
    paper_tp_trade_through_usd: float = 0.10  # a take-profit needs price beyond it by this much, not a touch
    paper_order_ttl_minutes: int = 30  # an unfilled entry order is cancelled after this
    paper_signal_max_age_minutes: int = 20  # an approved decision older than this is not traded
    paper_max_hold_hours: float = 72.0  # an open position is closed at market after this
    paper_max_leverage: float = 10.0  # notional cap: equity x this
    paper_min_qty_oz: float = 0.01

    # --- Risk Officer's deterministic rules ---
    paper_reference_equity: float = 10_000.0  # USD; sizes the example position until Phase 6
    risk_per_trade_pct: float = 1.0
    risk_stop_atr_multiple: float = 1.5  # stop distance in H4 ATRs
    risk_min_rr: float = 1.5
    risk_event_blackout_hours: float = 2.0
    # Lowest snapshot quality a trade may rest on: "valid" (default) or "warning".
    risk_min_data_quality: Literal["valid", "warning"] = "valid"
    risk_officer_can_veto: bool = True  # the Risk Officer rating a proposal "unacceptable" also vetoes it

    # --- Debate and reassessment (Phase 4) ---
    debate_enabled: bool = True
    debate_max_rounds: int = 2
    debate_token_budget: int = 80_000  # input + output tokens across all debate and reassessment calls

    # --- Consensus engine (Phase 4): deterministic, see docs/ARCHITECTURE.md section 9 ---
    consensus_threshold: float = 0.25  # |weighted score| for BUY / SELL
    consensus_strong_threshold: float = 0.6  # for STRONG_BUY / STRONG_SELL
    consensus_strong_judge_confidence: int = 70  # Claude must also be this confident for STRONG
    consensus_max_disagreement: float = 0.75  # weighted std of directions (0-1); above = NO_TRADE
    consensus_min_voters: int = 4  # fewer valid specialist votes = NO_TRADE
    consensus_evidence_target: float = 3.0  # independent supporting facts for a full evidence score
    consensus_weight_exponents: dict[str, float] = {
        "accuracy": 1.0,
        "calibration": 1.0,
        "evidence": 1.0,
        "freshness": 1.0,
        "timeframe": 1.0,
    }
    consensus_timeframe_relevance: dict[str, float] = {"H1": 0.6, "H4": 1.0, "D1": 1.0, "W1": 0.7}
    # News arriving during a run with at least this keyword relevance (see data/news_rules.py) forces NO_TRADE.
    critical_news_min_relevance: int = 3

    # --- Claude as the final judge of market direction (approved by the user). ---
    # Runs only when ANTHROPIC_API_KEY is set. It produces a research verdict; it never places trades.
    anthropic_api_key: SecretStr = Field(default=SecretStr(""))
    claude_judge_enabled: bool = True
    claude_judge_model: str = "claude-opus-5-5"
    claude_judge_effort: Literal["low", "medium", "high", "xhigh", "max"] = "high"
    # Cost control: hard cap on API calls per UTC day, and the automatic cadence (0 = on demand only).
    claude_judge_max_calls_per_day: int = 24
    claude_judge_interval_minutes: int = 60

    # --- OpenAI (registry id "openai"), usable for analyst roles once approved there and enabled here.
    openai_api_key: SecretStr = Field(default=SecretStr(""))
    openai_model: str = "gpt-5-mini"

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
