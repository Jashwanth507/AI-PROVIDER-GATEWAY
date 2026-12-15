"""Audit trail helpers for privileged admin actions."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import String, or_, select
from sqlalchemy.orm import Session

from app.auth.context import UserContext
from app.core import log_context
from app.models import AuditLog


def record_audit(
    session: Session,
    *,
    actor: UserContext | None,
    action: str,
    target_type: str,
    target_id: str,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
) -> AuditLog:
    """Stage one audit row; the caller commits it with its transaction."""
    entry = AuditLog(
        actor_user_id=actor.user_id if actor else None,
        actor_email=actor.email if actor else None,
        action=action,
        target_type=target_type,
        target_id=str(target_id),
        before=before,
        after=after,
        request_id=log_context.request_id_var.get(),
    )
    session.add(entry)
    return entry


def list_audit_logs(
    session: Session,
    *,
    actor: str | None = None,
    action: str | None = None,
    target_type: str | None = None,
    target_id: str | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[AuditLog]:
    stmt = select(AuditLog)
    if actor:
        stmt = stmt.where(
            or_(
                AuditLog.actor_email.ilike(f"%{actor}%"),
                AuditLog.actor_user_id.cast(String).ilike(f"%{actor}%"),
            )
        )
    if action:
        stmt = stmt.where(AuditLog.action == action)
    if target_type:
        stmt = stmt.where(AuditLog.target_type == target_type)
    if target_id:
        stmt = stmt.where(AuditLog.target_id == target_id)
    if start is not None:
        stmt = stmt.where(AuditLog.created_at >= start)
    if end is not None:
        stmt = stmt.where(AuditLog.created_at <= end)
    return list(
        session.scalars(
            stmt.order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
            .limit(limit)
            .offset(offset)
        ).all()
    )
