"""Registration and login domain services."""

import re
import secrets
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.passwords import hash_password, verify_password
from app.models import (
    Tenant,
    TenantStatus,
    User,
    UserRole,
    UserStatus,
    Wallet,
    WalletStatus,
)

_SLUG_PATTERN = re.compile(r"[^a-z0-9]+")

# Used to keep verification time similar when the email does not exist,
# reducing user-enumeration through timing.
_DUMMY_HASH = hash_password(secrets.token_urlsafe(16))


class EmailAlreadyRegisteredError(Exception):
    """The normalized email already belongs to a user."""


class TenantSlugConflictError(Exception):
    """The tenant slug could not be made unique."""


def normalize_email(email: str) -> str:
    return email.strip().lower()


def _slug_base(name: str) -> str:
    slug = _SLUG_PATTERN.sub("-", name.strip().lower()).strip("-")
    return slug[:48] or "tenant"


def _unique_tenant_slug(session: Session, name: str) -> str:
    base = _slug_base(name)
    slug = base
    while session.scalar(select(Tenant.id).where(Tenant.slug == slug)) is not None:
        slug = f"{base}-{secrets.token_hex(3)}"[:64]
    return slug


def register_tenant_owner(
    session: Session,
    *,
    name: str,
    email: str,
    password: str,
    tenant_name: str,
) -> tuple[Tenant, User]:
    """Create a tenant and its first owner in a single transaction."""
    normalized_email = normalize_email(email)

    if (
        session.scalar(
            select(User.id).where(func.lower(User.email) == normalized_email)
        )
        is not None
    ):
        raise EmailAlreadyRegisteredError

    tenant = Tenant(
        name=tenant_name.strip(),
        slug=_unique_tenant_slug(session, tenant_name),
        status=TenantStatus.ACTIVE,
    )
    session.add(tenant)
    session.flush()  # assign tenant.id for the wallet

    # New tenants start with a zero-balance wallet: no free credits.
    session.add(
        Wallet(
            tenant_id=tenant.id,
            balance=Decimal("0"),
            reserved_balance=Decimal("0"),
            currency="INR",
            status=WalletStatus.ACTIVE,
        )
    )

    user = User(
        tenant=tenant,
        email=normalized_email,
        full_name=name.strip(),
        password_hash=hash_password(password),
        # The first user of a tenant is its owner. The client cannot choose
        # this role.
        role=UserRole.TENANT_ADMIN,
        status=UserStatus.ACTIVE,
    )
    session.add(user)

    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        if (
            session.scalar(
                select(User.id).where(func.lower(User.email) == normalized_email)
            )
            is not None
        ):
            raise EmailAlreadyRegisteredError from exc
        raise TenantSlugConflictError from exc

    return tenant, user


def authenticate_user(session: Session, email: str, password: str) -> User | None:
    """Return an active user with valid credentials, otherwise None.

    Always returns None for inactive users/tenants so callers can keep the
    error response generic.
    """
    normalized_email = normalize_email(email)
    user = session.scalar(
        select(User).where(func.lower(User.email) == normalized_email)
    )

    if user is None:
        verify_password(password, _DUMMY_HASH)
        return None

    if not verify_password(password, user.password_hash):
        return None

    if user.status != UserStatus.ACTIVE:
        return None

    if user.tenant is None or user.tenant.status != TenantStatus.ACTIVE:
        return None

    return user
