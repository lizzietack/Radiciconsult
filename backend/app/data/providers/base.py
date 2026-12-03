"""Shared provider plumbing: typed errors and a guarded HTTP GET.

Adapters only ever perform GET requests against data endpoints.
"""

from datetime import UTC, datetime

import httpx


class ProviderError(Exception):
    """Base class. `kind` is surfaced in provider status."""

    kind = "error"

    def __init__(self, provider: str, message: str, status_code: int | None = None):
        super().__init__(f"{provider}: {message}")
        self.provider = provider
        self.status_code = status_code
        self.message = message


class ProviderNotConfigured(ProviderError):
    kind = "not_configured"


class ProviderAuthError(ProviderError):
    kind = "auth_error"


class ProviderAccessDenied(ProviderError):
    """Authenticated but the plan does not include this endpoint (e.g. premium-only)."""

    kind = "access_denied"


class ProviderRateLimited(ProviderError):
    kind = "rate_limited"


class ProviderUnavailable(ProviderError):
    kind = "unavailable"


class ProviderBadResponse(ProviderError):
    kind = "bad_response"


def utcnow() -> datetime:
    return datetime.now(UTC)


def _message(resp: httpx.Response) -> str:
    try:
        body = resp.json()
    except ValueError:
        return resp.text[:200]
    if isinstance(body, dict):
        for k in ("errorMessage", "error_message", "error", "message"):
            if k in body:
                return str(body[k])[:200]
    return str(body)[:200]


async def guarded_get(
    client: httpx.AsyncClient,
    provider: str,
    url: str,
    *,
    params: dict | None = None,
    headers: dict | None = None,
) -> httpx.Response:
    try:
        resp = await client.get(url, params=params, headers=headers)
    except httpx.TimeoutException as e:
        raise ProviderUnavailable(provider, f"timeout: {e}") from e
    except httpx.HTTPError as e:
        raise ProviderUnavailable(provider, f"{type(e).__name__}: {e}") from e
    if resp.status_code == 401:
        raise ProviderAuthError(provider, _message(resp), 401)
    if resp.status_code == 403:
        raise ProviderAccessDenied(provider, _message(resp), 403)
    if resp.status_code == 429:
        raise ProviderRateLimited(provider, _message(resp), 429)
    if resp.status_code >= 500:
        raise ProviderUnavailable(provider, f"HTTP {resp.status_code}: {_message(resp)}", resp.status_code)
    if resp.status_code >= 400:
        raise ProviderBadResponse(provider, f"HTTP {resp.status_code}: {_message(resp)}", resp.status_code)
    return resp


def json_body(resp: httpx.Response, provider: str):
    try:
        return resp.json()
    except ValueError as e:
        raise ProviderBadResponse(provider, "response is not JSON") from e
