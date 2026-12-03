"""API-key authentication. The key lives only in backend/frontend-server env, never in browser code."""

import hmac
from typing import Annotated

from fastapi import Depends, HTTPException, Security, status
from fastapi.security import APIKeyHeader

from app.core.config import Settings, get_settings

_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def require_api_key(
    key: Annotated[str | None, Security(_header)], settings: Annotated[Settings, Depends(get_settings)]
) -> None:
    expected = settings.api_key.get_secret_value()
    if not expected:
        # Fail closed: an unconfigured key means the API is locked, not open.
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "API_KEY not configured on server")
    if not key or not hmac.compare_digest(key, expected):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid or missing API key")
