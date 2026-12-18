"""Wallet endpoints: developer reads and super-admin billing operations."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.context import UserContext
from app.auth.dependencies import (
    TenantIdentity,
    get_tenant_identity,
    require_super_admin,
)
from app.db.session import get_db
from app.models import ApiRequest, Tenant, Transaction, TransactionType, Wallet
from app.schemas.wallet import (
    AdminAdjustmentRequest,
    AdminCreditRequest,
    AdminPriceCreateRequest,
    AdminPriceOut,
    ReconciliationItemOut,
    WalletOut,
    WalletTransactionList,
    WalletTransactionOut,
)
from app.services import pricing as pricing_service
from app.services import audit as audit_service
from app.services import wallet as wallet_service
from app.services.wallet import InsufficientBalance, WalletInactive, WalletNotFound

public_router = APIRouter(prefix="/v1", tags=["wallet"])
admin_router = APIRouter(prefix="/admin", tags=["admin"])


def _wallet_totals(db: Session, tenant_id: uuid.UUID) -> tuple[Decimal, Decimal]:
    """Lifetime CREDIT/DEBIT ledger totals (balance projection is maintained
    transactionally; totals are derived from the immutable ledger)."""
    rows = db.execute(
        select(Transaction.transaction_type, func.coalesce(func.sum(Transaction.amount), 0))
        .where(
            Transaction.tenant_id == tenant_id,
            Transaction.transaction_type.in_(
                [TransactionType.CREDIT, TransactionType.DEBIT]
            ),
        )
        .group_by(Transaction.transaction_type)
    ).all()
    totals = {kind: Decimal(total or 0) for kind, total in rows}
    return (
        totals.get(TransactionType.CREDIT, Decimal("0")),
        totals.get(TransactionType.DEBIT, Decimal("0")),
    )


def _wallet_out(wallet: Wallet, db: Session) -> WalletOut:
    total_credited, total_debited = _wallet_totals(db, wallet.tenant_id)
    return WalletOut(
        id=wallet.id,
        tenant_id=wallet.tenant_id,
        balance=wallet.balance,
        reserved_balance=wallet.reserved_balance,
        available_balance=wallet.balance - wallet.reserved_balance,
        total_credited=total_credited,
        total_debited=total_debited,
        currency=wallet.currency,
        status=wallet.status.value,
        updated_at=wallet.updated_at,
    )


def _transaction_out(transaction: Transaction) -> WalletTransactionOut:
    return WalletTransactionOut(
        id=transaction.id,
        transaction_type=transaction.transaction_type.value,
        amount=transaction.amount,
        balance_before=transaction.balance_before,
        balance_after=transaction.balance_after,
        status=transaction.status.value,
        reference_id=transaction.reference_id,
        description=transaction.description,
        created_at=transaction.created_at,
    )


def _price_out(price) -> AdminPriceOut:
    return AdminPriceOut(
        id=price.id,
        model_id=price.model_id,
        currency=price.currency,
        input_price_per_million=price.input_price_per_million,
        output_price_per_million=price.output_price_per_million,
        version=price.version,
        effective_from=price.effective_from,
        effective_to=price.effective_to,
        is_active=price.is_active,
    )


@public_router.get("/wallet", response_model=WalletOut, summary="Current tenant wallet")
def get_my_wallet(
    context: TenantIdentity = Depends(get_tenant_identity),
    db: Session = Depends(get_db),
) -> WalletOut:
    try:
        wallet = wallet_service.get_wallet(db, context.tenant_id)
    except WalletNotFound as exc:
        raise HTTPException(status_code=404, detail="Wallet not found") from exc
    return _wallet_out(wallet, db)


@public_router.get(
    "/wallet/transactions",
    response_model=WalletTransactionList,
    summary="Tenant ledger history (paginated)",
)
def list_my_transactions(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    context: TenantIdentity = Depends(get_tenant_identity),
    db: Session = Depends(get_db),
) -> WalletTransactionList:
    transactions = wallet_service.list_transactions(
        db, context.tenant_id, limit=limit, offset=offset
    )
    return WalletTransactionList(
        data=[_transaction_out(transaction) for transaction in transactions],
        limit=limit,
        offset=offset,
    )


@public_router.get(
    "/wallet/reservations",
    response_model=WalletTransactionList,
    summary="Tenant reservation history (paginated)",
)
def list_my_reservations(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    context: TenantIdentity = Depends(get_tenant_identity),
    db: Session = Depends(get_db),
) -> WalletTransactionList:
    transactions = wallet_service.list_transactions(
        db,
        context.tenant_id,
        limit=limit,
        offset=offset,
        transaction_type=TransactionType.RESERVATION,
    )
    return WalletTransactionList(
        data=[_transaction_out(transaction) for transaction in transactions],
        limit=limit,
        offset=offset,
    )


@admin_router.get(
    "/wallets",
    response_model=list[WalletOut],
    summary="List tenant wallets (super-admin)",
)
def admin_list_wallets(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _: UserContext = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> list[WalletOut]:
    wallets = db.scalars(
        select(Wallet)
        .order_by(Wallet.created_at.desc(), Wallet.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    names = dict(
        db.execute(
            select(Tenant.id, Tenant.name).where(
                Tenant.id.in_([wallet.tenant_id for wallet in wallets])
            )
        ).all()
    ) if wallets else {}
    return [
        _wallet_out(wallet, db).model_copy(update={"tenant_name": names.get(wallet.tenant_id)})
        for wallet in wallets
    ]


@admin_router.get(
    "/wallets/{tenant_id}/transactions",
    response_model=WalletTransactionList,
    summary="Inspect one tenant wallet ledger (super-admin)",
)
def admin_list_wallet_transactions(
    tenant_id: uuid.UUID,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _: UserContext = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> WalletTransactionList:
    transactions = wallet_service.list_transactions(
        db, tenant_id, limit=limit, offset=offset
    )
    return WalletTransactionList(
        data=[_transaction_out(transaction) for transaction in transactions],
        limit=limit,
        offset=offset,
    )


@admin_router.get(
    "/wallets/{tenant_id}",
    response_model=WalletOut,
    summary="Inspect one tenant wallet",
)
def admin_get_wallet(
    tenant_id: uuid.UUID,
    _: UserContext = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> WalletOut:
    try:
        wallet = wallet_service.get_wallet(db, tenant_id)
    except WalletNotFound as exc:
        raise HTTPException(status_code=404, detail="Wallet not found") from exc
    return _wallet_out(wallet, db)


@admin_router.post(
    "/wallets/{tenant_id}/credits",
    response_model=WalletTransactionOut,
    status_code=status.HTTP_201_CREATED,
    summary="Credit a tenant wallet (audited, idempotent)",
)
def admin_credit_wallet(
    tenant_id: uuid.UUID,
    payload: AdminCreditRequest,
    admin: UserContext = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> WalletTransactionOut:
    try:
        transaction = wallet_service.credit(
            db,
            tenant_id=tenant_id,
            amount=payload.amount,
            reason=payload.reason,
            operation_id=payload.operation_id,
            actor=f"{admin.email} ({admin.user_id})",
        )
    except WalletNotFound as exc:
        raise HTTPException(status_code=404, detail="Wallet not found") from exc
    except WalletInactive as exc:
        raise HTTPException(status_code=409, detail="Wallet is not active") from exc
    audit_service.record_audit(
        db,
        actor=admin,
        action="wallet.credit",
        target_type="wallet",
        target_id=str(tenant_id),
        after={
            "amount": str(payload.amount),
            "reason": payload.reason,
            "operation_id": payload.operation_id,
            "transaction_id": str(transaction.id),
        },
    )
    db.commit()
    return _transaction_out(transaction)


@admin_router.post(
    "/wallets/{tenant_id}/adjustments",
    response_model=WalletTransactionOut,
    status_code=status.HTTP_201_CREATED,
    summary="Adjust a tenant wallet with a mandatory reason",
)
def admin_adjust_wallet(
    tenant_id: uuid.UUID,
    payload: AdminAdjustmentRequest,
    admin: UserContext = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> WalletTransactionOut:
    try:
        transaction = wallet_service.adjust(
            db,
            tenant_id=tenant_id,
            amount=payload.amount,
            reason=payload.reason,
            operation_id=payload.operation_id,
            actor=f"{admin.email} ({admin.user_id})",
        )
    except WalletNotFound as exc:
        raise HTTPException(status_code=404, detail="Wallet not found") from exc
    except WalletInactive as exc:
        raise HTTPException(status_code=409, detail="Wallet is not active") from exc
    except InsufficientBalance as exc:
        raise HTTPException(
            status_code=409, detail="Adjustment exceeds available balance"
        ) from exc
    audit_service.record_audit(
        db,
        actor=admin,
        action="wallet.adjustment",
        target_type="wallet",
        target_id=str(tenant_id),
        after={
            "amount": str(payload.amount),
            "reason": payload.reason,
            "operation_id": payload.operation_id,
            "transaction_id": str(transaction.id),
        },
    )
    db.commit()
    return _transaction_out(transaction)


@admin_router.post(
    "/pricing",
    response_model=AdminPriceOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new developer price version for a model",
)
def admin_create_price(
    payload: AdminPriceCreateRequest,
    admin: UserContext = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> AdminPriceOut:
    try:
        price = pricing_service.configure_model_price(
            db,
            model_id=payload.model_id,
            input_price_per_million=payload.input_price_per_million,
            output_price_per_million=payload.output_price_per_million,
            currency=payload.currency,
            effective_from=payload.effective_from,
            provider_input_cost_per_million=payload.provider_input_cost_per_million,
            provider_output_cost_per_million=payload.provider_output_cost_per_million,
        )
    except pricing_service.PricingModelNotFound as exc:
        raise HTTPException(status_code=404, detail="Model not found") from exc
    audit_service.record_audit(
        db,
        actor=admin,
        action="pricing.configure",
        target_type="model",
        target_id=str(payload.model_id),
        after={
            "currency": price.currency,
            "input_price_per_million": str(price.input_price_per_million),
            "output_price_per_million": str(price.output_price_per_million),
            "version": price.version,
        },
    )
    db.commit()
    return _price_out(price)


@admin_router.get(
    "/pricing/readiness",
    summary="Production pricing activation readiness report (read-only)",
)
def admin_pricing_readiness(
    _: UserContext = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> dict:
    from app.services.pricing_readiness import pricing_readiness

    return pricing_readiness(db)


@admin_router.get(
    "/pricing/{model_id}",
    response_model=AdminPriceOut,
    summary="Active price for a model",
)
def admin_get_price(
    model_id: uuid.UUID,
    _: UserContext = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> AdminPriceOut:
    price = pricing_service.get_active_price(db, model_id)
    if price is None:
        raise HTTPException(status_code=404, detail="No active price")
    return _price_out(price)


@admin_router.get(
    "/billing/reconciliation",
    response_model=list[ReconciliationItemOut],
    summary="Requests awaiting billing reconciliation",
)
def admin_list_reconciliation(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _: UserContext = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> list[ReconciliationItemOut]:
    rows = db.scalars(
        select(ApiRequest)
        .where(ApiRequest.billing_status == "reconciliation_required")
        .order_by(ApiRequest.created_at.desc(), ApiRequest.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return [
        ReconciliationItemOut(
            request_id=row.request_id,
            tenant_id=row.tenant_id,
            billing_status=row.billing_status,
            requested_model=row.requested_model,
            served_model=row.served_model,
            reservation_id=row.reservation_id,
            developer_charge=row.developer_charge,
            created_at=row.created_at,
        )
        for row in rows
    ]
