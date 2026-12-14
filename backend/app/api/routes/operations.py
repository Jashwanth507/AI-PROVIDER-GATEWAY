"""Super-admin operations visibility endpoints.

Read-only overview of pending billing work (reconciliation backlog, stale
reservations, failed transactions, circuit state) plus one bounded,
idempotent, audited sweep that flags aged stuck reservations for normal
reconciliation. The sweep never settles/releases money and never touches
the ledger.
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.auth.context import UserContext
from app.auth.dependencies import require_super_admin
from app.db.session import get_db
from app.schemas.operations import (
    AlertDispatchOut,
    AlertEvaluationOut,
    MarkStaleRequest,
    MarkStaleResponseOut,
    OperationsOverviewOut,
)
from app.services import alerting as alerting_service
from app.services import operations as operations_service

admin_router = APIRouter(prefix="/admin/operations", tags=["admin"])
alerts_router = APIRouter(prefix="/admin/alerts", tags=["admin"])


@admin_router.get(
    "/overview",
    response_model=OperationsOverviewOut,
    summary="Reconciliation backlog, stale reservations, circuit state",
)
def operations_overview(
    stale_minutes: int = Query(default=30, ge=1, le=10080),
    _: UserContext = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> OperationsOverviewOut:
    return OperationsOverviewOut(
        **operations_service.operations_overview(
            db, stale_minutes=stale_minutes
        )
    )


@admin_router.post(
    "/stale-reservations/mark-reconciliation",
    response_model=MarkStaleResponseOut,
    summary="Flag aged stuck reservations for reconciliation (audited, idempotent)",
)
def mark_stale_reservations(
    payload: MarkStaleRequest,
    admin: UserContext = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> MarkStaleResponseOut:
    marked = operations_service.mark_stale_reservations(
        db,
        admin=admin,
        older_than_minutes=payload.older_than_minutes,
        limit=payload.limit,
    )
    return MarkStaleResponseOut(marked=len(marked), request_ids=marked)


@alerts_router.post(
    "/test",
    response_model=AlertDispatchOut,
    summary="Dispatch a safe test alert (never affects customers or billing)",
)
def test_alert(
    _: UserContext = Depends(require_super_admin),
) -> AlertDispatchOut:
    return AlertDispatchOut(**alerting_service.dispatch_test_alert())


@alerts_router.post(
    "/evaluate",
    response_model=AlertEvaluationOut,
    summary="Evaluate operational alert conditions and dispatch (cooldown applies)",
)
def evaluate_alerts(
    _: UserContext = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> AlertEvaluationOut:
    results = alerting_service.dispatch_evaluated(db)
    return AlertEvaluationOut(
        alerts=[AlertDispatchOut(**result) for result in results]
    )
