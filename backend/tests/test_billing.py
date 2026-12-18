from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Wallet
from tests.factories import create_tenant, create_transaction, create_wallet


def test_wallet_defaults(db_session: Session) -> None:
    tenant = create_tenant(db_session)
    wallet = Wallet(tenant_id=tenant.id)
    db_session.add(wallet)
    db_session.commit()

    assert wallet.balance == Decimal("0")
    assert wallet.reserved_balance == Decimal("0")
    assert wallet.currency == "INR"


def test_wallet_rejects_negative_balance(db_session: Session) -> None:
    tenant = create_tenant(db_session)

    with pytest.raises(IntegrityError):
        create_wallet(db_session, tenant, balance=Decimal("-0.01"))

    db_session.rollback()


def test_wallet_rejects_reserved_balance_above_balance(
    db_session: Session,
) -> None:
    tenant = create_tenant(db_session)

    with pytest.raises(IntegrityError):
        create_wallet(
            db_session,
            tenant,
            balance=Decimal("10"),
            reserved=Decimal("10.01"),
        )

    db_session.rollback()


def test_wallet_is_unique_per_tenant(db_session: Session) -> None:
    tenant = create_tenant(db_session)
    create_wallet(db_session, tenant)
    db_session.commit()

    with pytest.raises(IntegrityError):
        create_wallet(db_session, tenant)

    db_session.rollback()


def test_transaction_idempotency_key_is_unique_per_tenant(
    db_session: Session,
) -> None:
    tenant = create_tenant(db_session)
    wallet = create_wallet(db_session, tenant)
    create_transaction(db_session, wallet, idempotency_key="same-key")
    db_session.commit()

    with pytest.raises(IntegrityError):
        create_transaction(db_session, wallet, idempotency_key="same-key")

    db_session.rollback()


def test_same_idempotency_key_is_allowed_for_different_tenants(
    db_session: Session,
) -> None:
    first_tenant = create_tenant(db_session)
    second_tenant = create_tenant(db_session)
    first_wallet = create_wallet(db_session, first_tenant)
    second_wallet = create_wallet(db_session, second_tenant)

    create_transaction(db_session, first_wallet, idempotency_key="shared-key")
    create_transaction(db_session, second_wallet, idempotency_key="shared-key")
    db_session.commit()


def test_transaction_rejects_non_positive_amount(db_session: Session) -> None:
    tenant = create_tenant(db_session)
    wallet = create_wallet(db_session, tenant)

    with pytest.raises(IntegrityError):
        create_transaction(db_session, wallet, amount=Decimal("0"))

    db_session.rollback()


def test_wallet_transactions_relationship(db_session: Session) -> None:
    tenant = create_tenant(db_session)
    wallet = create_wallet(db_session, tenant)
    transaction = create_transaction(db_session, wallet)
    db_session.commit()

    assert wallet.transactions == [transaction]
    assert transaction.wallet.id == wallet.id
    assert transaction.tenant.id == tenant.id


def test_admin_wallet_list_includes_workspace_name(client, db_session) -> None:
    from sqlalchemy import select

    from app.models import User, UserRole
    from tests.auth_helpers import auth_header, login, register

    assert register(client, email="owner@example.com", tenant_name="Owner Workspace").status_code == 201
    user = db_session.scalar(select(User).where(User.email == "owner@example.com"))
    user.role = UserRole.SUPER_ADMIN
    db_session.commit()
    token = login(client, email="owner@example.com")
    response = client.get("/admin/wallets", headers=auth_header(token))
    assert response.status_code == 200, response.text
    assert "Owner Workspace" in [row["tenant_name"] for row in response.json()]
