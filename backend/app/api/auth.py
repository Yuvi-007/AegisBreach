"""The X-API-Key check on every route but /health.

This lives beside the routes, not in core/, because core/ ships inside the
`aegisbreach` command and the API does not. Keeping the only FastAPI import on
this side of the line means installing the command does not install a web
framework it never serves. The parts that merely read the environment stay in
core/security.py, where the command can use them.
"""

import hashlib
import secrets
from typing import Annotated

from fastapi import HTTPException, Security, status
from fastapi.security import APIKeyHeader

from ..core.security import (
    API_KEY_ENV,
    API_KEY_HEADER,
    auth_disabled_for_development,
    configured_api_key,
)

_api_key_header = APIKeyHeader(
    name=API_KEY_HEADER,
    auto_error=False,
    description=f"API key; must match the server's {API_KEY_ENV} setting.",
)


def verify_api_key(provided: Annotated[str | None, Security(_api_key_header)]) -> None:
    """FastAPI dependency that rejects requests without the right X-API-Key.

    Fails closed: with no key configured, every request is rejected unless
    AEGIS_ENV=development. Clients get the same 401 either way, so they can't
    tell a missing server key from a wrong one.
    """
    expected = configured_api_key()
    if expected is None:
        if auth_disabled_for_development():
            return
        raise _unauthorized()
    if provided is None or not _keys_match(provided, expected):
        raise _unauthorized()


def _keys_match(provided: str, expected: str) -> bool:
    """Constant-time comparison. Hashing first makes both sides the same length
    (so the length isn't leaked either) and handles non-ASCII header values,
    which compare_digest rejects for str input."""
    provided_hash = hashlib.sha256(provided.encode("utf-8", "surrogateescape")).digest()
    expected_hash = hashlib.sha256(expected.encode("utf-8")).digest()
    return secrets.compare_digest(provided_hash, expected_hash)


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or missing API key",
        headers={"WWW-Authenticate": API_KEY_HEADER},
    )
