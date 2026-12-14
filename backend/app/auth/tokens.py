"""JWT access token creation and validation."""

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt

from app.core.config import settings

# Only symmetric algorithms are supported. "none" and asymmetric algorithms
# are rejected so a misconfigured secret can never disable signature checks.
ALLOWED_ALGORITHMS = frozenset({"HS256", "HS384", "HS512"})
TOKEN_TYPE = "access"


class JwtNotConfiguredError(RuntimeError):
    """Raised when JWT settings are missing or unusable."""


def _secret() -> str:
    secret = settings.jwt_secret.get_secret_value()
    if not secret:
        raise JwtNotConfiguredError("JWT_SECRET is not configured")
    return secret


def _algorithm() -> str:
    algorithm = settings.jwt_algorithm.upper()
    if algorithm not in ALLOWED_ALGORITHMS:
        raise JwtNotConfiguredError(
            f"JWT_ALGORITHM must be one of {sorted(ALLOWED_ALGORITHMS)}"
        )
    return algorithm


def create_access_token(
    *,
    user_id: uuid.UUID,
    tenant_id: uuid.UUID,
    role: str,
    expires_delta: timedelta | None = None,
) -> str:
    """Sign a short-lived access token for a user."""
    now = datetime.now(timezone.utc)
    expires_at = now + (
        expires_delta
        if expires_delta is not None
        else timedelta(minutes=settings.access_token_expire_minutes)
    )
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "tenant_id": str(tenant_id),
        "role": role,
        "type": TOKEN_TYPE,
        "iat": now,
        "exp": expires_at,
        "jti": uuid.uuid4().hex,
    }
    return jwt.encode(payload, _secret(), algorithm=_algorithm())


def decode_access_token(token: str) -> dict[str, Any]:
    """Validate signature and expiration, returning the claims.

    Raises ``jwt.InvalidTokenError`` (including ``ExpiredSignatureError``) or
    ``JwtNotConfiguredError``.
    """
    payload = jwt.decode(
        token,
        _secret(),
        algorithms=[_algorithm()],
        options={"require": ["exp", "iat", "sub", "tenant_id"]},
    )
    if payload.get("type") != TOKEN_TYPE:
        raise jwt.InvalidTokenError("unexpected token type")
    return payload
