"""Owner test allowance: the operator's own workspace is funded on demand."""

from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Transaction, TransactionType, UserRole
from app.services.wallet import InsufficientBalance, ensure_wallet, reserve, settle
from tests.factories import create_tenant, create_user


def test_customer_workspace_with_empty_wallet_is_still_refused(db_session: Session) -> None:
    tenant = create_tenant(db_session)
    create_user(db_session, tenant, role=UserRole.DEVELOPER)
    ensure_wallet(db_session, tenant.id)

    with pytest.raises(InsufficientBalance):
        reserve(db_session, tenant_id=tenant.id, amount=Decimal("5"), gateway_request_id="gw-c")

    credits = db_session.scalars(
        select(Transaction).where(
            Transaction.tenant_id == tenant.id,
            Transaction.transaction_type == TransactionType.CREDIT,
        )
    ).all()
    assert credits == []


def test_owner_workspace_is_topped_up_for_reservation_and_overrun(db_session: Session) -> None:
    tenant = create_tenant(db_session)
    create_user(db_session, tenant, role=UserRole.SUPER_ADMIN)
    wallet = ensure_wallet(db_session, tenant.id)

    reservation = reserve(
        db_session, tenant_id=tenant.id, amount=Decimal("5"), gateway_request_id="gw-o"
    )
    assert reservation.amount == Decimal("5")

    outcome = settle(
        db_session, tenant_id=tenant.id, gateway_request_id="gw-o", charge=Decimal("7")
    )
    db_session.refresh(wallet)

    assert outcome.charge == Decimal("7")
    assert wallet.balance == Decimal("0")
    assert wallet.reserved_balance == Decimal("0")
    credits = db_session.scalars(
        select(Transaction).where(
            Transaction.tenant_id == tenant.id,
            Transaction.transaction_type == TransactionType.CREDIT,
        )
    ).all()
    assert sorted(c.amount for c in credits) == [Decimal("2"), Decimal("5")]
    assert all("owner test allowance" in c.description for c in credits)

    # Idempotent: the same request does not add a second allowance.
    again = reserve(
        db_session, tenant_id=tenant.id, amount=Decimal("5"), gateway_request_id="gw-o"
    )
    assert again.id == reservation.id
