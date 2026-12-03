"""Chat adapters returning JSON that matches a schema. Synchronous: they run inside Celery tasks.

Every adapter raises LLMError with a `kind` the router records:
  unavailable | timeout | model_not_found | auth | bad_request | refused | truncated | bad_response
"""

import json
import time
from dataclasses import dataclass

import anthropic
import httpx

from app.core.config import get_settings
from app.llm.registry import ModelSpec


@dataclass
class ChatResult:
    text: str
    served_model: str
    tokens_in: int
    tokens_out: int
    latency_ms: int


class LLMError(Exception):
    def __init__(self, kind: str, message: str):
        super().__init__(f"{kind}: {message}")
        self.kind = kind
        self.message = message


def _http_error(e: httpx.HTTPError) -> LLMError:
    if isinstance(e, httpx.TimeoutException):
        return LLMError("timeout", str(e) or type(e).__name__)
    return LLMError("unavailable", f"{type(e).__name__}: {e}")


def ollama_chat(
    spec: ModelSpec,
    system: str,
    messages: list[dict],
    schema: dict,
    max_tokens: int,
    transport: httpx.BaseTransport | None = None,
) -> ChatResult:
    s = get_settings()
    body = {
        "model": spec.model,
        "messages": [{"role": "system", "content": system}, *messages],
        "format": schema,  # Ollama constrains generation to this JSON schema
        "stream": False,
        "keep_alive": s.ollama_keep_alive,
        "options": {"temperature": 0.2, "num_ctx": s.ollama_num_ctx, "num_predict": max_tokens}
        | spec.options,
    }
    t0 = time.monotonic()
    try:
        with httpx.Client(
            base_url=spec.base_url or s.ollama_base_url,
            timeout=s.llm_local_timeout_seconds,
            transport=transport,
        ) as c:
            r = c.post("/api/chat", json=body)
    except httpx.HTTPError as e:
        raise _http_error(e) from e
    ms = int((time.monotonic() - t0) * 1000)
    if r.status_code == 404:
        raise LLMError(
            "model_not_found", f"{spec.model} is not installed in Ollama (run: ollama pull {spec.model})"
        )
    if r.status_code >= 400:
        raise LLMError(
            "bad_request" if r.status_code < 500 else "unavailable", f"HTTP {r.status_code}: {r.text[:200]}"
        )
    try:
        data = r.json()
        text = data["message"]["content"]
    except (ValueError, KeyError, TypeError) as e:
        raise LLMError("bad_response", f"unexpected Ollama reply: {r.text[:200]}") from e
    if data.get("done_reason") == "length":
        raise LLMError("truncated", f"reply hit num_predict={max_tokens}")
    return ChatResult(
        text,
        data.get("model", spec.model),
        data.get("prompt_eval_count") or 0,
        data.get("eval_count") or 0,
        ms,
    )


def anthropic_chat(
    spec: ModelSpec, system: str, messages: list[dict], schema: dict, max_tokens: int, client=None
) -> ChatResult:
    key = spec.api_key()
    if not key and client is None:
        raise LLMError("auth", f"{spec.api_key_env} is not set")
    client = client or anthropic.Anthropic(api_key=key, timeout=get_settings().llm_cloud_timeout_seconds)
    t0 = time.monotonic()
    try:
        resp = client.messages.create(
            model=spec.model,
            max_tokens=max_tokens,
            system=system,
            messages=messages,
            output_config={"effort": "medium", "format": {"type": "json_schema", "schema": schema}},
        )
    except anthropic.AuthenticationError as e:
        raise LLMError("auth", "API key rejected") from e
    except anthropic.NotFoundError as e:
        raise LLMError("model_not_found", e.message) from e
    except anthropic.BadRequestError as e:
        raise LLMError("bad_request", e.message) from e
    except anthropic.APITimeoutError as e:
        raise LLMError("timeout", "Anthropic API timed out") from e
    except anthropic.APIConnectionError as e:
        raise LLMError("unavailable", "could not reach the Anthropic API") from e
    except anthropic.APIStatusError as e:
        raise LLMError("unavailable", f"HTTP {e.status_code}: {e.message}") from e
    ms = int((time.monotonic() - t0) * 1000)
    if resp.stop_reason == "refusal":
        raise LLMError("refused", "the model declined")
    if resp.stop_reason == "max_tokens":
        raise LLMError("truncated", f"reply hit max_tokens={max_tokens}")
    text = next((b.text for b in resp.content if b.type == "text"), None)
    if text is None:
        raise LLMError("bad_response", "no text in reply")
    return ChatResult(text, resp.model, resp.usage.input_tokens, resp.usage.output_tokens, ms)


def openai_compatible_chat(
    spec: ModelSpec,
    system: str,
    messages: list[dict],
    schema: dict,
    max_tokens: int,
    transport: httpx.BaseTransport | None = None,
) -> ChatResult:
    key = spec.api_key()
    if not key:
        raise LLMError("auth", f"{spec.api_key_env} is not set")
    max_tokens = spec.max_output_tokens or max_tokens
    body = {
        "model": spec.model,
        "messages": [{"role": "system", "content": system}, *messages],
        spec.token_param: max_tokens,
        "temperature": 0.2,
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "report", "schema": schema, "strict": True},
        },
    } | spec.options
    body = {k: v for k, v in body.items() if v is not None}
    t0 = time.monotonic()
    try:
        with httpx.Client(
            base_url=spec.base_url or "",
            timeout=get_settings().llm_cloud_timeout_seconds,
            headers={"Authorization": f"Bearer {key}"},
            transport=transport,
        ) as c:
            r = c.post("/chat/completions", json=body)
    except httpx.HTTPError as e:
        raise _http_error(e) from e
    ms = int((time.monotonic() - t0) * 1000)
    if r.status_code in (401, 403):
        raise LLMError("auth", f"HTTP {r.status_code}")
    if r.status_code == 404:
        raise LLMError("model_not_found", r.text[:200])
    if r.status_code >= 400:
        raise LLMError(
            "bad_request" if r.status_code < 500 else "unavailable", f"HTTP {r.status_code}: {r.text[:200]}"
        )
    try:
        data = r.json()
        choice = data["choices"][0]
        text = choice["message"]["content"]
        usage = data.get("usage") or {}
    except (ValueError, KeyError, IndexError, TypeError) as e:
        raise LLMError("bad_response", r.text[:200]) from e
    if choice.get("finish_reason") == "length":
        raise LLMError("truncated", f"reply hit max_tokens={max_tokens}")
    return ChatResult(
        text,
        data.get("model", spec.model),
        usage.get("prompt_tokens", 0),
        usage.get("completion_tokens", 0),
        ms,
    )


def chat(
    spec: ModelSpec, system: str, messages: list[dict], schema: dict, max_tokens: int, **kw
) -> ChatResult:
    fn = {"ollama": ollama_chat, "anthropic": anthropic_chat, "openai_compatible": openai_compatible_chat}[
        spec.provider
    ]
    return fn(spec, system, messages, schema, max_tokens, **kw)


def dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)
