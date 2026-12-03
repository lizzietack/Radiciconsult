"""Unit tests for Ollama client response handling and failure modes.

These use an in-process transport; they verify parsing/fallback logic only and are NOT
evidence of a live Ollama integration (see tests/integration for that).
"""

import httpx

from app.llm.ollama import OllamaClient


def _transport(handler):
    return httpx.MockTransport(handler)


async def test_reachable_lists_models():
    def handler(req: httpx.Request):
        if req.url.path == "/api/version":
            return httpx.Response(200, json={"version": "0.5.4"})
        if req.url.path == "/api/tags":
            return httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "name": "llama3.1:8b",
                            "size": 4_920_000_000,
                            "details": {
                                "family": "llama",
                                "parameter_size": "8.0B",
                                "quantization_level": "Q4_K_M",
                            },
                        }
                    ]
                },
            )
        if req.url.path == "/api/ps":
            return httpx.Response(200, json={"models": []})
        return httpx.Response(404)

    c = OllamaClient("http://ollama:11434", transport=_transport(handler))
    st = await c.status("llama3.1:8b")
    await c.aclose()
    assert st.reachable and st.version == "0.5.4"
    assert st.models[0]["size_gb"] == 4.92
    assert st.default_model_available


async def test_default_model_missing_flagged():
    def handler(req):
        return httpx.Response(
            200, json={"version": "x"} if req.url.path == "/api/version" else {"models": []}
        )

    c = OllamaClient("http://o", transport=_transport(handler))
    st = await c.status("qwen2.5:14b")
    await c.aclose()
    assert st.reachable and not st.default_model_available


async def test_unreachable_is_reported_not_raised():
    def handler(req):
        raise httpx.ConnectError("connection refused")

    c = OllamaClient("http://o", transport=_transport(handler))
    st = await c.status("m")
    await c.aclose()
    assert not st.reachable and "ConnectError" in st.error


async def test_server_error_is_reported():
    c = OllamaClient("http://o", transport=_transport(lambda r: httpx.Response(500)))
    st = await c.status()
    await c.aclose()
    assert not st.reachable
