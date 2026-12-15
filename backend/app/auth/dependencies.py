"""FastAPI dependencies for JWT users and API keys."""

import ipaddress
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import InvalidTokenError
from sqlalchemy import select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.auth.context import ApiKeyContext, UserContext
from app.auth.scopes import ALLOWED_SCOPES
from app.auth.tokens import JwtNotConfiguredError, decode_access_token
from app.auth.utils import as_utc
from app.core.config import settings
from app.db.session import get_db
from app.models import ApiKey, Tenant, TenantStatus, User, UserRole, UserStatus
from app.security.api_keys import parse_api_key, verify_api_key

logger = logging.getLogger(__name__)

bearer_scheme = HTTPBearer(auto_error=False)


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or missing credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )


def _bearer_token(
    credentials: HTTPAuthorizationCredentials | None,
) -> str:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _unauthorized()
    token = credentials.credentials.strip()
    if not token:
        raise _unauthorized()
    return token


def _jwt_configured() -> bool:
    return bool(settings.jwt_secret.get_secret_value())


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> UserContext:
    """Validate a JWT and return the authenticated user context.

    The tenant is read from the database user record, never from the token's
    tenant claim or any client-supplied value.
    """
    token = _bearer_token(credentials)
    if not _jwt_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="JWT authentication is not configured",
        )

    try:
        payload = decode_access_token(token)
        user_id = uuid.UUID(payload["sub"])
    except JwtNotConfiguredError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="JWT authentication is not configured",
        ) from exc
    except (InvalidTokenError, KeyError, ValueError) as exc:
        raise _unauthorized() from exc

    user = db.get(User, user_id)
    if user is None or user.status != UserStatus.ACTIVE:
        raise _unauthorized()

    tenant = db.get(Tenant, user.tenant_id)
    if tenant is None or tenant.status != TenantStatus.ACTIVE:
        raise _unauthorized()

    return UserContext(
        user_id=user.id,
        tenant_id=user.tenant_id,
        role=user.role.value,
        email=user.email,
    )


def _client_ip() -> str | None:
    """Client IP from request context (set by RequestContextMiddleware).

    X-Forwarded-For is honored only when TRUST_PROXY_HEADERS is enabled
    (the first hop is taken as-is, so only enable behind a trusted proxy
    that overwrites client-supplied forwarding headers).
    """
    from app.core import log_context

    if settings.trust_proxy_headers:
        forwarded = log_context.forwarded_for_var.get()
        if forwarded:
            return forwarded.split(",")[0].strip()
    return log_context.client_ip_var.get()


def _ip_allowed(allowed: list[str] | None, client_ip: str | None) -> bool:
    if not allowed:
        return True
    if not client_ip:
        return False
    try:
        address = ipaddress.ip_address(client_ip)
    except ValueError:
        return False
    for entry in allowed:
        try:
            network = ipaddress.ip_network(entry, strict=False)
        except ValueError:
            continue
        if address.version == network.version and address in network:
            return True
    return False


def get_api_key_context(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> ApiKeyContext:
    """Validate an ``aig_live_<prefix>_<secret>`` API key.

    Prefixes are not unique, so the secret hash is verified against every key
    sharing the prefix. Tenant and user come from the matched database rows.
    """
    raw_key = _bearer_token(credentials)
    parsed = parse_api_key(raw_key)
    if parsed is None:
        raise _unauthorized()
    prefix, _secret = parsed

    candidates = db.scalars(
        select(ApiKey).where(ApiKey.key_prefix == prefix)
    ).all()
    matched = next(
        (key for key in candidates if verify_api_key(raw_key, key.key_hash)),
        None,
    )
    if matched is None:
        raise _unauthorized()

    now = datetime.now(timezone.utc)
    expires_at = as_utc(matched.expires_at)
    if (
        not matched.is_active
        or matched.revoked_at is not None
        or (expires_at is not None and expires_at <= now)
    ):
        raise _unauthorized()

    if matched.user_id is None:
        raise _unauthorized()

    if not _ip_allowed(matched.allowed_ips, _client_ip()):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "ip_not_allowed",
                "message": "IP address is not allowed for this API key",
            },
        )

    user = db.get(User, matched.user_id)
    tenant = db.get(Tenant, matched.tenant_id)
    if (
        user is None
        or user.tenant_id != matched.tenant_id
        or user.status != UserStatus.ACTIVE
        or tenant is None
        or tenant.status != TenantStatus.ACTIVE
    ):
        raise _unauthorized()

    # Keys may carry scopes from an older allowlist; unknown values are ignored.
    scopes = frozenset(
        scope for scope in (matched.scopes or []) if scope in ALLOWED_SCOPES
    )
    context = ApiKeyContext(
        tenant_id=matched.tenant_id,
        user_id=matched.user_id,
        api_key_id=matched.id,
        scopes=scopes,
        daily_spend_cap=matched.daily_spend_cap,
        monthly_spend_cap=matched.monthly_spend_cap,
        tenant_monthly_spend_cap=tenant.monthly_spend_cap,
    )

    # Best-effort usage tracking: never fail authentication over it.
    try:
        db.execute(
            update(ApiKey)
            .where(ApiKey.id == matched.id)
            .values(last_used_at=now)
        )
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        logger.warning("Could not update last_used_at for API key")

    return context


def require_scope(required_scope: str):
    """Dependency factory enforcing that the API key carries a scope."""
    if required_scope not in ALLOWED_SCOPES:
        raise ValueError(f"Unknown scope: {required_scope}")

    def scope_checker(
        context: ApiKeyContext = Depends(get_api_key_context),
    ) -> ApiKeyContext:
        if not context.has_scope(required_scope):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"API key is missing required scope: {required_scope}",
            )
        return context

    return scope_checker


def require_super_admin(
    context: UserContext = Depends(get_current_user),
) -> UserContext:
    """JWT dependency for platform-level administration."""
    if context.role != UserRole.SUPER_ADMIN.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Super administrator access required",
        )
    return context


@dataclass(frozen=True)
class TenantIdentity:
    """Tenant resolved from either a dashboard JWT or a gateway API key."""

    tenant_id: uuid.UUID
    user_id: uuid.UUID | None
    api_key_id: uuid.UUID | None
    scopes: frozenset[str] = frozenset()


def get_tenant_identity(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> TenantIdentity:
    """Dual auth for tenant read endpoints used by both UI and SDK clients.

    Gateway generation endpoints keep requiring API keys; wallet reads accept
    the dashboard JWT as well so the logged-in UI does not need a key.
    """
    token = _bearer_token(credentials)
    if token.startswith("aig_live_"):
        context = get_api_key_context(credentials, db)
        return TenantIdentity(
            tenant_id=context.tenant_id,
            user_id=context.user_id,
            api_key_id=context.api_key_id,
            scopes=context.scopes,
        )
    context = get_current_user(credentials, db)
    return TenantIdentity(
        tenant_id=context.tenant_id,
        user_id=context.user_id,
        api_key_id=None,
    )
