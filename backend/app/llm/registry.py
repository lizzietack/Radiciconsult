"""Model registry loaded from YAML (see app/llm/models.yaml)."""

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml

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
    options: dict = field(default_factory=dict, hash=False)

    def api_key(self) -> str:
        """Read from the environment by name. The anthropic key also comes from settings (.env)."""
        if not self.api_key_env:
            return ""
        if self.api_key_env == "ANTHROPIC_API_KEY":
            return get_settings().anthropic_api_key.get_secret_value()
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


class RegistryError(ValueError):
    pass


def parse(text: str) -> dict[str, ModelSpec]:
    s = get_settings()
    raw = yaml.safe_load(text) or {}
    out: dict[str, ModelSpec] = {}
    for m in raw.get("models", []):
        m = dict(m)
        m["model"] = str(m["model"]).replace("${OLLAMA_DEFAULT_MODEL}", s.ollama_default_model)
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
