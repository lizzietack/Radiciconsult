"""Minimal Ollama HTTP client (Phase 1: connectivity + model inventory).

Inference, routing and fallback chains arrive in Phase 3 (see docs/ARCHITECTURE.md §10).
"""

from dataclasses import dataclass, field

import httpx


@dataclass
class OllamaStatus:
    reachable: bool
    base_url: str
    version: str | None = None
    models: list[dict] = field(default_factory=list)
    loaded_models: list[str] = field(default_factory=list)
    error: str | None = None
    default_model_available: bool = False


class OllamaClient:
    def __init__(
        self, base_url: str, timeout: float = 5.0, transport: httpx.AsyncBaseTransport | None = None
    ):
        self.base_url = base_url.rstrip("/")
        self._client = httpx.AsyncClient(base_url=self.base_url, timeout=timeout, transport=transport)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def status(self, default_model: str | None = None) -> OllamaStatus:
        try:
            v = await self._client.get("/api/version")
            v.raise_for_status()
            tags = await self._client.get("/api/tags")
            tags.raise_for_status()
            models = [
                {
                    "name": m.get("name"),
                    "size_gb": round((m.get("size") or 0) / 1e9, 2),
                    "family": (m.get("details") or {}).get("family"),
                    "parameter_size": (m.get("details") or {}).get("parameter_size"),
                    "quantization": (m.get("details") or {}).get("quantization_level"),
                }
                for m in tags.json().get("models", [])
            ]
            loaded: list[str] = []
            ps = await self._client.get("/api/ps")
            if ps.status_code == 200:
                loaded = [m.get("name") for m in ps.json().get("models", [])]
        except (httpx.HTTPError, ValueError) as e:
            return OllamaStatus(reachable=False, base_url=self.base_url, error=f"{type(e).__name__}: {e}")
        names = {m["name"] for m in models}
        return OllamaStatus(
            reachable=True,
            base_url=self.base_url,
            version=v.json().get("version"),
            models=models,
            loaded_models=loaded,
            default_model_available=bool(default_model) and default_model in names,
        )
