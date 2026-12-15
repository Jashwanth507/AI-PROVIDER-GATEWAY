"""Registration and login domain services."""

import re
import secrets
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.passwords import hash_password, verify_password
from app.auth.utils import as_utc
from app.core.config import settings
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


class GoogleAccountConflictError(Exception):
    """The Google subject does not match the account owning this email."""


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

    # New tenants get the configured sign-up credit (default ₹10) recorded as
    # a normal ledger credit, inside the same transaction as tenant + user.
    wallet = Wallet(
        tenant_id=tenant.id,
        balance=Decimal("0"),
        reserved_balance=Decimal("0"),
        currency="INR",
        status=WalletStatus.ACTIVE,
    )
    session.add(wallet)
    session.flush()
    if settings.signup_credit > 0:
        from app.services import wallet as wallet_service

        wallet_service.credit(
            session,
            tenant_id=tenant.id,
            amount=settings.signup_credit,
            reason="Sign-up credit",
            operation_id=f"signup:{tenant.id}",
            actor="system",
            commit=False,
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
    error response generic. Five consecutive failures lock the account for
    ``LOGIN_LOCKOUT_MINUTES`` (default 15).
    """
    normalized_email = normalize_email(email)
    user = session.scalar(
        select(User).where(func.lower(User.email) == normalized_email)
    )

    if user is None:
        verify_password(password, _DUMMY_HASH)
        return None

    now = datetime.now(timezone.utc)
    locked_until = as_utc(user.locked_until) if user.locked_until else None
    if locked_until is not None and locked_until > now:
        # Still verify to keep timing uniform; never reveal the lockout.
        verify_password(password, user.password_hash or _DUMMY_HASH)
        return None

    if not verify_password(password, user.password_hash):
        user.failed_login_attempts = (user.failed_login_attempts or 0) + 1
        if user.failed_login_attempts >= max(1, settings.login_max_failures):
            user.locked_until = now + timedelta(
                minutes=max(1, settings.login_lockout_minutes)
            )
            user.failed_login_attempts = 0
        session.commit()
        return None

    if user.status != UserStatus.ACTIVE:
        return None

    if user.tenant is None or user.tenant.status != TenantStatus.ACTIVE:
        return None

    if user.failed_login_attempts or user.locked_until:
        user.failed_login_attempts = 0
        user.locked_until = None
        session.commit()

    return user


def _create_google_tenant(session: Session, *, name: str, email: str) -> tuple[Tenant, User]:
    """Create tenant + wallet (sign-up credit) for a new Google user."""
    normalized_email = normalize_email(email)
    display = name.strip() or normalized_email.split("@")[0]
    tenant = Tenant(
        name=f"{display}'s workspace",
        slug=_unique_tenant_slug(session, display),
        status=TenantStatus.ACTIVE,
    )
    session.add(tenant)
    session.flush()

    wallet = Wallet(
        tenant_id=tenant.id,
        balance=Decimal("0"),
        reserved_balance=Decimal("0"),
        currency="INR",
        status=WalletStatus.ACTIVE,
    )
    session.add(wallet)
    session.flush()
    if settings.signup_credit > 0:
        from app.services import wallet as wallet_service

        wallet_service.credit(
            session,
            tenant_id=tenant.id,
            amount=settings.signup_credit,
            reason="Sign-up credit",
            operation_id=f"signup:{tenant.id}",
            actor="system",
            commit=False,
        )

    user = User(
        tenant=tenant,
        email=normalized_email,
        full_name=display,
        password_hash=None,  # Google-only account
        google_sub=None,  # set by the caller after linking
        auth_provider="google",
        role=UserRole.TENANT_ADMIN,  # self-registered users are never admins
        status=UserStatus.ACTIVE,
    )
    session.add(user)
    session.commit()
    return tenant, user


def resolve_google_user(
    session: Session, *, email: str, name: str, google_sub: str
) -> User:
    """Find or create the user for a verified Google identity.

    Matching order: google_sub first, then the (verified) email. An email
    account is linked only when it has no other Google subject.
    """
    normalized_email = normalize_email(email)

    user = session.scalar(select(User).where(User.google_sub == google_sub))
    if user is None:
        user = session.scalar(
            select(User).where(func.lower(User.email) == normalized_email)
        )
        if user is not None:
            if user.google_sub is None:
                user.google_sub = google_sub
                user.auth_provider = (
                    "google" if user.password_hash is None else "password+google"
                )
                session.commit()
            elif user.google_sub != google_sub:
                raise GoogleAccountConflictError
    else:
        return user

    if user is None:
        _tenant, user = _create_google_tenant(session, name=name, email=normalized_email)
        user.google_sub = google_sub
        session.commit()
        session.refresh(user)
    return user
