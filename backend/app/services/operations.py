"""Operational visibility: pending billing work and stale reservations.

Read-only overview plus one idempotent, audited sweep that flips aged
``reserved`` requests (whose stream finalizer never ran — e.g. process
kill mid-stream) to ``reconciliation_required`` so they enter the normal
reconciliation queue. The sweep never settles/releases money, never
touches the ledger, and is a no-op when nothing is stale.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from app.auth.context import UserContext
from app.models import ApiRequest, Transaction, TransactionStatus, TransactionType
from app.routing.dependencies import get_circuit_breaker_registry
from app.services.reconciliation import _append_audit

logger = logging.getLogger(__name__)


def _cutoff(older_than_minutes: int) -> datetime:
    return datetime.now(timezone.utc) - timedelta(minutes=older_than_minutes)


def operations_overview(
    session: Session, *, stale_minutes: int = 30, stale_limit: int = 50
) -> dict:
    cutoff = _cutoff(stale_minutes)

    recon_count = int(
        session.execute(
            select(func.count()).select_from(ApiRequest).where(
                ApiRequest.billing_status == "reconciliation_required"
            )
        ).scalar()
        or 0
    )
    oldest_recon = session.execute(
        select(func.min(ApiRequest.created_at)).where(
            ApiRequest.billing_status == "reconciliation_required"
        )
    ).scalar()

    stale_rows = list(
        session.scalars(
            select(ApiRequest)
            .where(
                ApiRequest.billing_status == "reserved",
                ApiRequest.created_at < cutoff,
            )
            .order_by(ApiRequest.created_at.asc(), ApiRequest.id.asc())
            .limit(stale_limit)
        ).all()
    )
    now = datetime.now(timezone.utc)

    def _age_minutes(created: datetime) -> float:
        created_at = created if created.tzinfo else created.replace(tzinfo=timezone.utc)
        return max(0.0, (now - created_at).total_seconds() / 60.0)

    pending_reservations = int(
        session.execute(
            select(func.count()).select_from(Transaction).where(
                Transaction.transaction_type == TransactionType.RESERVATION,
                Transaction.status == TransactionStatus.PENDING,
            )
        ).scalar()
        or 0
    )
    failed_transactions = int(
        session.execute(
            select(func.count()).select_from(Transaction).where(
                Transaction.status == TransactionStatus.FAILED
            )
        ).scalar()
        or 0
    )

    return {
        "reconciliation_required_count": recon_count,
        "oldest_reconciliation_at": oldest_recon.isoformat() if oldest_recon else None,
        "pending_reservations_count": pending_reservations,
        "failed_transactions_count": failed_transactions,
        "stale_reservations": [
            {
                "request_id": row.request_id,
                "tenant_id": str(row.tenant_id),
                "provider_name": row.provider_name,
                "model_name": row.served_model or row.model_name,
                "stream_status": row.stream_status,
                "billing_status": row.billing_status,
                "created_at": row.created_at.isoformat() if row.created_at else None,
                "age_minutes": round(_age_minutes(row.created_at), 1)
                if row.created_at
                else None,
            }
            for row in stale_rows
        ],
        "circuit_breakers": {
            name: {
                "state": item.get("state"),
                "consecutive_failures": item.get("consecutive_failures"),
            }
            for name, item in sorted(get_circuit_breaker_registry().snapshot().items())
        },
    }


def mark_stale_reservations(
    session: Session,
    *,
    admin: UserContext,
    older_than_minutes: int = 30,
    limit: int = 100,
) -> list[str]:
    """Flip aged stuck ``reserved`` rows to ``reconciliation_required``.

    Idempotent: flipped rows no longer match the ``reserved`` filter.
    Ledger and wallet balances are untouched (holds stay in place until
    an operator settles/releases through normal reconciliation).
    """
    cutoff = _cutoff(older_than_minutes)
    rows = list(
        session.scalars(
            select(ApiRequest)
            .where(
                and_(
                    ApiRequest.billing_status == "reserved",
                    ApiRequest.created_at < cutoff,
                )
            )
            .order_by(ApiRequest.created_at.asc(), ApiRequest.id.asc())
            .limit(limit)
            .with_for_update()
        ).all()
    )

    marked: list[str] = []
    marked_rows: list[tuple[str, uuid.UUID]] = []
    for row in rows:
        _append_audit(
            row,
            action="stale_reservation_sweep",
            admin=admin,
            reason=(
                "Request remained reserved/started beyond the stale "
                "threshold without finalization; flagged for reconciliation"
            ),
            evidence=None,
            note=f"older_than_minutes={older_than_minutes}",
            previous_status="reserved",
            resulting_status="reconciliation_required",
            ledger_reference=None,
            usage_record_id=None,
        )
        row.billing_status = "reconciliation_required"
        marked.append(row.request_id)
        marked_rows.append((row.request_id, row.tenant_id))

    session.commit()

    from app.services import webhooks as _webhooks

    for request_id, tenant_id in marked_rows:
        _webhooks.deliver_event(
            session,
            tenant_id=tenant_id,
            event_type="reconciliation.required",
            data={"request_id": request_id},
            dedup_key=f"request:{request_id}",
        )
    if marked:
        logger.info(
            "Stale reservation sweep marked %d request(s) for reconciliation",
            len(marked),
        )
    return marked
