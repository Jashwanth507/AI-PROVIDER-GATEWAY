"""Super-admin wallet reconciliation endpoints.

All routes require a database-backed super-admin JWT. The endpoints never
return API keys, JWTs, provider credentials or request headers.
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.auth.context import UserContext
from app.auth.dependencies import require_super_admin
from app.db.session import get_db
from app.schemas.reconciliation import (
    AdminReconciliationKeepPendingRequest,
    AdminReconciliationReleaseRequest,
    AdminReconciliationSettleRequest,
    ReconciliationActionOut,
    ReconciliationAuditOut,
    ReconciliationDetailOut,
    serialize_ledger,
    serialize_usage,
)
from app.services import reconciliation as reconciliation_service
from app.services.reconciliation import ReconciliationError

admin_router = APIRouter(
    prefix="/admin/billing/reconciliation", tags=["admin"]
)


def _http_error(exc: ReconciliationError) -> HTTPException:
    return HTTPException(
        status_code=exc.http_status,
        detail={"code": exc.code, "message": str(exc)},
    )


def _settlement_blocker(
    inspection: reconciliation_service.ReconciliationInspection,
) -> str | None:
    if inspection.request.billing_status == "settled":
        return "The request is already settled."
    if inspection.request.billing_status == "released":
        return "The request was released; settlement is not allowed."
    if inspection.settlement is not None:
        return "A settlement ledger entry already exists."
    if inspection.release is not None:
        return "A release ledger entry already exists."
    return inspection.settlement_issue


def _release_blocker(
    inspection: reconciliation_service.ReconciliationInspection,
) -> str | None:
    if inspection.request.billing_status == "settled":
        return "The request is settled; release is not allowed."
    if inspection.request.billing_status == "released":
        return "The request is already released."
    if inspection.settlement is not None:
        return "A settlement ledger entry exists; release is not allowed."
    if inspection.release is not None:
        return "A release ledger entry already exists."
    return inspection.release_issue


def _detail(
    inspection: reconciliation_service.ReconciliationInspection,
) -> ReconciliationDetailOut:
    request = inspection.request
    audit_entries = [
        ReconciliationAuditOut(**entry) for entry in inspection.audit_entries
    ]
    last_reviewed_at = (
        inspection.audit_entries[-1].get("timestamp")
        if inspection.audit_entries
        else None
    )
    return ReconciliationDetailOut(
        request_id=request.request_id,
        tenant_id=request.tenant_id,
        requested_model=request.requested_model,
        served_model=request.served_model,
        provider_name=request.provider_name,
        status_code=request.status_code,
        stream_status=request.stream_status,
        billing_status=request.billing_status,
        reservation_id=(
            inspection.reservation.id
            if inspection.reservation is not None
            else None
        ),
        reservation_amount=(
            inspection.reservation.amount
            if inspection.reservation is not None
            else None
        ),
        reservation_status=(
            inspection.reservation.status.value
            if inspection.reservation is not None
            else None
        ),
        reservation_outstanding=inspection.reservation_outstanding,
        currency=request.currency,
        developer_charge=request.developer_charge,
        pricing_version=request.pricing_version,
        usage=serialize_usage(inspection.usage),
        settlement=serialize_ledger(
            inspection.settlement
        ),
        release=serialize_ledger(inspection.release),
        calculated_charge=inspection.calculated_charge,
        settlement_allowed=(
            inspection.settlement_allowed
            and _settlement_blocker(inspection) is None
        ),
        release_allowed=(
            inspection.release_allowed
            and _release_blocker(inspection) is None
        ),
        settlement_blocker=_settlement_blocker(inspection),
        release_blocker=_release_blocker(inspection),
        reconciliation_reason=inspection.reconciliation_reason,
        created_at=request.created_at,
        last_reviewed_at=last_reviewed_at,
        audit_entries=audit_entries,
    )


@admin_router.get(
    "/{gateway_request_id}",
    response_model=ReconciliationDetailOut,
    summary="Inspect one reconciliation-required request",
)
def admin_inspect_reconciliation(
    gateway_request_id: str,
    _: UserContext = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> ReconciliationDetailOut:
    try:
        inspection = reconciliation_service.inspect_request(
            db, gateway_request_id
        )
    except ReconciliationError as exc:
        raise _http_error(exc) from exc
    return _detail(inspection)


@admin_router.post(
    "/{gateway_request_id}/settle",
    response_model=ReconciliationActionOut,
    summary="Settle using verified provider usage (super-admin only)",
)
def admin_settle_reconciliation(
    gateway_request_id: str,
    payload: AdminReconciliationSettleRequest,
    admin: UserContext = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> ReconciliationActionOut:
    try:
        result = reconciliation_service.settle_request(
            db,
            gateway_request_id=gateway_request_id,
            admin=admin,
            reason=payload.reason,
            expected_usage_record_id=payload.expected_usage_record_id,
            confirm=payload.confirm,
            note=payload.note,
        )
    except ReconciliationError as exc:
        raise _http_error(exc) from exc
    return ReconciliationActionOut(
        request_id=gateway_request_id,
        action=result.action,
        billing_status=result.billing_status,
        idempotent=result.idempotent,
        ledger_reference=result.ledger_reference,
        message=result.message,
    )


@admin_router.post(
    "/{gateway_request_id}/release",
    response_model=ReconciliationActionOut,
    summary="Release a confirmed non-billable reservation (super-admin only)",
)
def admin_release_reconciliation(
    gateway_request_id: str,
    payload: AdminReconciliationReleaseRequest,
    admin: UserContext = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> ReconciliationActionOut:
    try:
        result = reconciliation_service.release_request(
            db,
            gateway_request_id=gateway_request_id,
            admin=admin,
            reason=payload.reason,
            evidence=payload.evidence,
            confirm=payload.confirm,
            note=payload.note,
        )
    except ReconciliationError as exc:
        raise _http_error(exc) from exc
    return ReconciliationActionOut(
        request_id=gateway_request_id,
        action=result.action,
        billing_status=result.billing_status,
        idempotent=result.idempotent,
        ledger_reference=result.ledger_reference,
        message=result.message,
    )


@admin_router.post(
    "/{gateway_request_id}/keep-pending",
    response_model=ReconciliationActionOut,
    summary="Record a review without changing financial state",
)
def admin_keep_reconciliation_pending(
    gateway_request_id: str,
    payload: AdminReconciliationKeepPendingRequest,
    admin: UserContext = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> ReconciliationActionOut:
    try:
        result = reconciliation_service.keep_pending(
            db,
            gateway_request_id=gateway_request_id,
            admin=admin,
            reason=payload.reason,
            note=payload.note,
        )
    except ReconciliationError as exc:
        raise _http_error(exc) from exc
    return ReconciliationActionOut(
        request_id=gateway_request_id,
        action=result.action,
        billing_status=result.billing_status,
        idempotent=result.idempotent,
        ledger_reference=result.ledger_reference,
        message=result.message,
    )
