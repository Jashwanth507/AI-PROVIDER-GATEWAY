"""Opaque refresh tokens: issue, rotate, revoke (stored only hashed)."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.utils import as_utc
from app.core.config import settings
from app.models import RefreshToken, TenantStatus, User, UserStatus


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _expiry() -> datetime:
    return datetime.now(timezone.utc) + timedelta(
        days=max(1, settings.refresh_token_expire_days)
    )


def issue_refresh_token(session: Session, user_id: uuid.UUID) -> str:
    raw = secrets.token_urlsafe(48)
    session.add(
        RefreshToken(user_id=user_id, token_hash=_hash(raw), expires_at=_expiry())
    )
    session.commit()
    return raw


def rotate_refresh_token(session: Session, raw: str) -> tuple[User, str] | None:
    """Validate + revoke the presented token and return (user, new raw token).

    Reuse of an already-revoked token is rejected (rotation is one-time).
    """
    row = session.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == _hash(raw))
    )
    if row is None or row.revoked_at is not None:
        return None
    if as_utc(row.expires_at) <= datetime.now(timezone.utc):
        return None

    user = session.get(User, row.user_id)
    if (
        user is None
        or user.status != UserStatus.ACTIVE
        or user.tenant is None
        or user.tenant.status != TenantStatus.ACTIVE
    ):
        return None

    new_raw = secrets.token_urlsafe(48)
    new_row = RefreshToken(
        user_id=row.user_id, token_hash=_hash(new_raw), expires_at=_expiry()
    )
    session.add(new_row)
    session.flush()
    row.revoked_at = datetime.now(timezone.utc)
    row.replaced_by_id = new_row.id
    session.commit()
    return user, new_raw


def revoke_refresh_token(session: Session, raw: str) -> bool:
    row = session.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == _hash(raw))
    )
    if row is None or row.revoked_at is not None:
        return False
    row.revoked_at = datetime.now(timezone.utc)
    session.commit()
    return True
