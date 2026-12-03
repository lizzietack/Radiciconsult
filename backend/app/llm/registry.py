"""Model registry loaded from YAML (see app/llm/models.yaml)."""

import os
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import SecretStr

from app.core.config import get_settings

BUNDLED = Path(__file__).with_name("models.yaml")
Provider = Literal["ollama", "anthropic", "openai_compatible"]


@dataclass(frozen=True)
class ModelSpec:
    id: str
    provider: Provider
    model: str
    local: bool
    approved: bool
    enabled: bool = True
    base_url: str | None = None
    api_key_env: str | None = None
    ctx_window: int | None = None
    est_ram_gb: float | None = None
    cost_in_per_mtok: float = 0.0
    cost_out_per_mtok: float = 0.0
    # ollama: extra model options. openai_compatible: extra request fields (null removes a default).
    options: dict = field(default_factory=dict, hash=False)
    # openai_compatible only: newer OpenAI models take max_completion_tokens instead of max_tokens.
    token_param: str = "max_tokens"
    # Overrides LLM_MAX_OUTPUT_TOKENS for this model: reasoning models spend output tokens on thinking.
    max_output_tokens: int | None = None

    def api_key(self) -> str:
        """Read by name: a secret setting of that name (from .env), else the process environment."""
        if not self.api_key_env:
            return ""
        v = getattr(get_settings(), self.api_key_env.lower(), None)
        if isinstance(v, SecretStr) and v.get_secret_value():
            return v.get_secret_value()
        return os.environ.get(self.api_key_env, "")

    def cost(self, tokens_in: int, tokens_out: int) -> float:
        return (tokens_in * self.cost_in_per_mtok + tokens_out * self.cost_out_per_mtok) / 1e6

    def public(self) -> dict:
        return {
            "id": self.id,
            "provider": self.provider,
            "model": self.model,
            "local": self.local,
            "approved": self.approved,
            "enabled": self.enabled,
            "ctx_window": self.ctx_window,
            "est_ram_gb": self.est_ram_gb,
            "cost_in_per_mtok": self.cost_in_per_mtok,
            "cost_out_per_mtok": self.cost_out_per_mtok,
            "key_configured": bool(self.api_key()) if self.api_key_env else None,
        }


_VAR = re.compile(r"\$\{([A-Z0-9_]+)\}")  # ${OLLAMA_DEFAULT_MODEL}, ${OPENAI_MODEL}: from settings


class RegistryError(ValueError):
    pass


def parse(text: str) -> dict[str, ModelSpec]:
    s = get_settings()
    raw = yaml.safe_load(text) or {}
    out: dict[str, ModelSpec] = {}
    for m in raw.get("models", []):
        m = dict(m)
        m["model"] = _VAR.sub(lambda v: str(getattr(s, v[1].lower(), "") or ""), str(m["model"]))
        if not m["model"]:
            raise RegistryError(f"model {m.get('id')}: model name is empty")
        if m["provider"] not in ("ollama", "anthropic", "openai_compatible"):
            raise RegistryError(f"model {m.get('id')}: unknown provider {m['provider']!r}")
        if m["provider"] == "ollama" and not m.get("local", True):
            raise RegistryError(f"model {m['id']}: ollama models are local")
        if m["id"] in out:
            raise RegistryError(f"duplicate model id {m['id']}")
        out[m["id"]] = ModelSpec(**m)
    return out


@lru_cache
def load(path: str = "") -> dict[str, ModelSpec]:
    p = Path(path or get_settings().model_registry_file or BUNDLED)
    return parse(p.read_text())
