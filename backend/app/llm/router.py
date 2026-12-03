"""Model router: picks the model for a role, enforces approval, falls back, repairs, and records usage.

Rules (docs/ARCHITECTURE.md section 10):
- Only models in the registry that are enabled AND approved are ever called. Cloud models also need
  CLOUD_LLM_ENABLED=true. A role assigned to a model that fails these checks is reported, never
  silently moved to another provider; only the configured fallback list is tried.
- Every attempt (success or failure) is written to model_usage with tokens, latency and cost.
- One local generation at a time (Redis lock), so two large models are never loaded together.
- A reply that fails validation gets one repair attempt on the same model.
"""

import contextlib
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import redis
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.llm import providers, registry
from app.llm.providers import ChatResult, LLMError
from app.llm.registry import ModelSpec
from app.models import ModelUsageRow

log = logging.getLogger(__name__)
LOCAL_LOCK = "hq:llm:local"


class InvalidOutput(ValueError):
    """Raised by a validator; the message is shown to the model in the repair attempt."""


@dataclass
class RouteResult:
    ok: bool
    value: Any = None
    model: ModelSpec | None = None
    served_model: str | None = None
    attempts: int = 0
    errors: list[str] = field(default_factory=list)
    tokens: int = 0  # input + output tokens across every attempt


def assigned_model(role: str) -> str:
    s = get_settings()
    if role in s.role_models:
        return s.role_models[role]
    return s.strategist_model if role == "strategist" else s.analyst_model


def usable(spec: ModelSpec | None, model_id: str) -> str | None:
    """Why a model may not be used, or None if it may."""
    if spec is None:
        return f"{model_id} is not in the model registry"
    if not spec.enabled:
        return f"{model_id} is disabled in the registry"
    if not spec.approved:
        return f"{model_id} is not approved; unapproved providers are never used"
    if not spec.local and not get_settings().cloud_llm_enabled:
        return f"{model_id} is a cloud model and CLOUD_LLM_ENABLED=false"
    return None


def chain(role: str, reg: dict[str, ModelSpec] | None = None) -> tuple[list[ModelSpec], list[str]]:
    reg = reg if reg is not None else registry.load()
    ids = [assigned_model(role), *get_settings().llm_fallback_models]
    out, skipped, seen = [], [], set()
    for mid in ids:
        if mid in seen:
            continue
        seen.add(mid)
        why = usable(reg.get(mid), mid)
        if why:
            skipped.append(why)
        else:
            out.append(reg[mid])
    return out, skipped


def _redis_lock(timeout: float):
    try:
        r = redis.Redis.from_url(get_settings().redis_url, socket_timeout=5)
        return r.lock(LOCAL_LOCK, timeout=timeout + 60, blocking_timeout=timeout * 2)
    except redis.RedisError:
        return None


class Router:
    def __init__(
        self,
        db: Session,
        run_id=None,
        reg: dict[str, ModelSpec] | None = None,
        chat_fn: Callable[..., ChatResult] = providers.chat,
        lock_factory: Callable[[float], Any] | None = _redis_lock,
    ):
        self.db, self.run_id, self.chat_fn, self.lock_factory = db, run_id, chat_fn, lock_factory
        self.reg = reg if reg is not None else registry.load()
        self.tokens_used = 0  # across all calls through this router

    def _record(
        self, role, spec: ModelSpec, attempt: int, outcome: str, res: ChatResult | None, error=None, ms=None
    ):
        tin, tout = (res.tokens_in, res.tokens_out) if res else (0, 0)
        self.db.add(
            ModelUsageRow(
                run_id=self.run_id,
                role=role,
                model_id=spec.id,
                provider=spec.provider,
                model=spec.model,
                served_model=res.served_model if res else None,
                local=spec.local,
                attempt=attempt,
                outcome=outcome,
                tokens_in=tin,
                tokens_out=tout,
                latency_ms=res.latency_ms if res else ms,
                est_cost_usd=spec.cost(tin, tout),
                error=(error or "")[:1000] or None,
            )
        )
        self.db.commit()

    def _call(self, spec: ModelSpec, system, messages, schema, max_tokens) -> ChatResult:
        if not spec.local or self.lock_factory is None:
            return self.chat_fn(spec, system, messages, schema, max_tokens)
        lock = self.lock_factory(get_settings().llm_local_timeout_seconds)
        if lock is None:
            return self.chat_fn(spec, system, messages, schema, max_tokens)
        try:
            got = lock.acquire()
        except redis.RedisError:
            got = None  # Redis down: proceed; the agents queue still runs one job at a time
        if got is False:
            raise LLMError("unavailable", "the local model is busy with another job")
        try:
            return self.chat_fn(spec, system, messages, schema, max_tokens)
        finally:
            if got:
                with contextlib.suppress(redis.RedisError):
                    lock.release()

    def complete(
        self,
        role: str,
        system: str,
        messages: list[dict],
        schema: dict,
        validate: Callable[[str], Any],
        max_tokens: int = 2048,
        label: str | None = None,
    ) -> RouteResult:
        """label: what usage rows record as the role (e.g. "technical:debate"); the model is still the
        one assigned to `role`."""
        models, skipped = chain(role, self.reg)
        rec = label or role
        result = RouteResult(ok=False, errors=list(skipped))
        if not models:
            result.errors.append("no usable model for this role")
            return result
        attempt = 0
        for spec in models:
            msgs = list(messages)
            for repair in (False, True):
                attempt += 1
                t0 = time.monotonic()
                try:
                    res = self._call(spec, system, msgs, schema, max_tokens)
                except LLMError as e:
                    ms = int((time.monotonic() - t0) * 1000)
                    self._record(rec, spec, attempt, e.kind, None, e.message, ms)
                    result.errors.append(f"{spec.id}: {e}")
                    break  # this model failed: next model in the chain
                result.tokens += res.tokens_in + res.tokens_out
                self.tokens_used += res.tokens_in + res.tokens_out
                try:
                    value = validate(res.text)
                except InvalidOutput as e:
                    self._record(rec, spec, attempt, "invalid_output", res, str(e))
                    result.errors.append(f"{spec.id}: invalid output: {e}")
                    if repair:
                        break
                    msgs = [
                        *msgs,
                        {"role": "assistant", "content": res.text},
                        {
                            "role": "user",
                            "content": f"Your reply was rejected: {e}\nReturn the corrected JSON only.",
                        },
                    ]
                    continue
                self._record(rec, spec, attempt, "ok", res)
                result.ok, result.value, result.model, result.served_model = (
                    True,
                    value,
                    spec,
                    res.served_model,
                )
                result.attempts = attempt
                return result
        result.attempts = attempt
        return result
