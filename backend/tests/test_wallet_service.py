"""Wallet ledger and pricing tests (SQLite unit level; no provider calls)."""

from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Transaction, TransactionStatus, TransactionType, Wallet
from app.services.pricing import (
    MONEY_QUANTUM,
    PricingModelNotFound,
    calculate_developer_charge,
    calculate_reservation,
    configure_model_price,
    estimate_input_tokens,
    get_active_price,
)
from app.services.wallet import (
    InsufficientBalance,
    SettlementExceedsReservation,
    adjust,
    credit,
    ensure_wallet,
    release,
    reserve,
    settle,
)
from tests.factories import create_model, create_provider, create_tenant


def _wallet_with_balance(db_session: Session, amount: Decimal = Decimal("100")):
    tenant = create_tenant(db_session)
    wallet = ensure_wallet(db_session, tenant.id)
    if amount > 0:
        credit(
            db_session,
            tenant_id=tenant.id,
            amount=amount,
            reason="test funding",
            operation_id=f"fund-{tenant.id}",
        )
    db_session.refresh(wallet)
    return tenant, wallet


def test_ensure_wallet_starts_at_zero(db_session: Session) -> None:
    tenant = create_tenant(db_session)

    wallet = ensure_wallet(db_session, tenant.id)

    assert wallet.balance == Decimal("0")
    assert wallet.reserved_balance == Decimal("0")
    assert wallet.currency == "INR"


def test_reserve_moves_funds_from_available(db_session: Session) -> None:
    tenant, wallet = _wallet_with_balance(db_session)

    reservation = reserve(
        db_session,
        tenant_id=tenant.id,
        amount=Decimal("60"),
        gateway_request_id="gw-1",
    )

    db_session.refresh(wallet)
    assert reservation.amount == Decimal("60")
    assert reservation.transaction_type is TransactionType.RESERVATION
    assert reservation.status is TransactionStatus.PENDING
    assert wallet.balance == Decimal("100")
    assert wallet.reserved_balance == Decimal("60")
    assert wallet.balance - wallet.reserved_balance == Decimal("40")


def test_insufficient_balance_leaves_wallet_untouched(
    db_session: Session,
) -> None:
    tenant, wallet = _wallet_with_balance(db_session)
    reserve(db_session, tenant_id=tenant.id, amount=Decimal("60"), gateway_request_id="gw-1")

    with pytest.raises(InsufficientBalance):
        reserve(db_session, tenant_id=tenant.id, amount=Decimal("60"), gateway_request_id="gw-2")

    db_session.refresh(wallet)
    assert wallet.reserved_balance == Decimal("60")
    assert wallet.balance == Decimal("100")


def test_settlement_charges_and_releases_remainder(db_session: Session) -> None:
    tenant, wallet = _wallet_with_balance(db_session)
    reserve(db_session, tenant_id=tenant.id, amount=Decimal("60"), gateway_request_id="gw-1")

    outcome = settle(
        db_session,
        tenant_id=tenant.id,
        gateway_request_id="gw-1",
        charge=Decimal("10"),
        pricing_version=1,
    )

    db_session.refresh(wallet)
    assert outcome.charge == Decimal("10")
    assert outcome.released == Decimal("50")
    assert wallet.balance == Decimal("90")
    assert wallet.reserved_balance == Decimal("0")

    settlement = db_session.get(Transaction, outcome.settlement_transaction_id)
    assert settlement.transaction_type is TransactionType.SETTLEMENT
    release_row = db_session.get(Transaction, outcome.release_transaction_id)
    assert release_row.transaction_type is TransactionType.RELEASE
    assert release_row.amount == Decimal("50")


def test_settlement_equal_to_reservation(db_session: Session) -> None:
    tenant, wallet = _wallet_with_balance(db_session)
    reserve(db_session, tenant_id=tenant.id, amount=Decimal("60"), gateway_request_id="gw-1")

    outcome = settle(
        db_session, tenant_id=tenant.id, gateway_request_id="gw-1", charge=Decimal("60")
    )

    db_session.refresh(wallet)
    assert outcome.released == Decimal("0")
    assert wallet.balance == Decimal("40")
    assert wallet.reserved_balance == Decimal("0")


def test_settlement_overrun_charges_available_balance(db_session: Session) -> None:
    tenant, wallet = _wallet_with_balance(db_session)
    reserve(db_session, tenant_id=tenant.id, amount=Decimal("10"), gateway_request_id="gw-1")

    outcome = settle(
        db_session, tenant_id=tenant.id, gateway_request_id="gw-1", charge=Decimal("11")
    )

    db_session.refresh(wallet)
    assert outcome.charge == Decimal("11")
    assert wallet.balance == Decimal("89")
    assert wallet.reserved_balance == Decimal("0")
    rows = db_session.scalars(
        select(Transaction).where(
            Transaction.reference_id == "gw-1",
            Transaction.transaction_type == TransactionType.SETTLEMENT,
        )
    ).all()
    assert len(rows) == 1
    assert rows[0].amount == Decimal("11")


def test_settlement_overrun_without_funds_raises(db_session: Session) -> None:
    tenant, wallet = _wallet_with_balance(db_session)
    reserve(db_session, tenant_id=tenant.id, amount=Decimal("10"), gateway_request_id="gw-1")
    wallet.balance = Decimal("10")  # available = 0 after the hold
    db_session.commit()

    with pytest.raises(SettlementExceedsReservation) as excinfo:
        settle(db_session, tenant_id=tenant.id, gateway_request_id="gw-1", charge=Decimal("11"))

    assert excinfo.value.shortfall == Decimal("1")
    db_session.refresh(wallet)
    assert wallet.reserved_balance == Decimal("10")
    assert wallet.balance == Decimal("10")


def test_release_returns_reserved_funds(db_session: Session) -> None:
    tenant, wallet = _wallet_with_balance(db_session)
    reserve(db_session, tenant_id=tenant.id, amount=Decimal("60"), gateway_request_id="gw-1")

    released = release(db_session, tenant_id=tenant.id, gateway_request_id="gw-1")

    db_session.refresh(wallet)
    assert released is not None
    assert released.amount == Decimal("60")
    assert wallet.reserved_balance == Decimal("0")
    assert wallet.balance == Decimal("100")


def test_duplicate_reservation_is_idempotent(db_session: Session) -> None:
    tenant, wallet = _wallet_with_balance(db_session)

    first = reserve(db_session, tenant_id=tenant.id, amount=Decimal("60"), gateway_request_id="gw-1")
    second = reserve(db_session, tenant_id=tenant.id, amount=Decimal("60"), gateway_request_id="gw-1")

    db_session.refresh(wallet)
    assert first.id == second.id
    assert wallet.reserved_balance == Decimal("60")


def test_duplicate_settlement_is_idempotent(db_session: Session) -> None:
    tenant, wallet = _wallet_with_balance(db_session)
    reserve(db_session, tenant_id=tenant.id, amount=Decimal("60"), gateway_request_id="gw-1")

    first = settle(db_session, tenant_id=tenant.id, gateway_request_id="gw-1", charge=Decimal("10"))
    second = settle(db_session, tenant_id=tenant.id, gateway_request_id="gw-1", charge=Decimal("10"))

    db_session.refresh(wallet)
    assert first.settlement_transaction_id == second.settlement_transaction_id
    assert wallet.balance == Decimal("90")
    assert db_session.scalar(
        select(func.count()).select_from(Transaction).where(Transaction.transaction_type == TransactionType.SETTLEMENT)
    ) == 1


def test_duplicate_release_is_idempotent(db_session: Session) -> None:
    tenant, wallet = _wallet_with_balance(db_session)
    reserve(db_session, tenant_id=tenant.id, amount=Decimal("60"), gateway_request_id="gw-1")

    first = release(db_session, tenant_id=tenant.id, gateway_request_id="gw-1")
    second = release(db_session, tenant_id=tenant.id, gateway_request_id="gw-1")

    db_session.refresh(wallet)
    assert first.id == second.id
    assert wallet.reserved_balance == Decimal("0")
    assert db_session.scalar(
        select(func.count()).select_from(Transaction).where(Transaction.transaction_type == TransactionType.RELEASE)
    ) == 1


def test_decimal_precision_is_preserved(db_session: Session) -> None:
    tenant, wallet = _wallet_with_balance(db_session, Decimal("0.000002"))
    reserve(db_session, tenant_id=tenant.id, amount=Decimal("0.000001"), gateway_request_id="gw-1")
    settle(db_session, tenant_id=tenant.id, gateway_request_id="gw-1", charge=Decimal("0.000001"))

    db_session.refresh(wallet)
    assert wallet.balance == Decimal("0.000001")
    assert wallet.reserved_balance == Decimal("0")


def test_adjustment_cannot_make_available_negative(db_session: Session) -> None:
    tenant, wallet = _wallet_with_balance(db_session, Decimal("10"))
    reserve(db_session, tenant_id=tenant.id, amount=Decimal("8"), gateway_request_id="gw-1")

    with pytest.raises(InsufficientBalance):
        adjust(
            db_session,
            tenant_id=tenant.id,
            amount=Decimal("-3"),
            reason="correction",
            operation_id="adj-1",
        )

    db_session.refresh(wallet)
    assert wallet.balance == Decimal("10")


def test_pricing_versions_and_charge_calculation(db_session: Session) -> None:
    provider = create_provider(db_session)
    model = create_model(db_session, provider, model_name="priced-model")

    first = configure_model_price(
        db_session,
        model_id=model.id,
        input_price_per_million=Decimal("10"),
        output_price_per_million=Decimal("30"),
    )
    assert first.version == 1
    assert get_active_price(db_session, model.id).id == first.id

    second = configure_model_price(
        db_session,
        model_id=model.id,
        input_price_per_million=Decimal("20"),
        output_price_per_million=Decimal("40"),
    )
    db_session.refresh(first)
    assert first.is_active is False
    assert get_active_price(db_session, model.id).id == second.id

    input_charge, output_charge, total = calculate_developer_charge(
        second, input_tokens=1000, output_tokens=500
    )
    # 1000 * 20 / 1M = 0.02 ; 500 * 40 / 1M = 0.02
    assert input_charge == Decimal("0.020000")
    assert output_charge == Decimal("0.020000")
    assert total == Decimal("0.040000")


def test_configure_price_unknown_model(db_session: Session) -> None:
    import uuid

    with pytest.raises(PricingModelNotFound):
        configure_model_price(
            db_session,
            model_id=uuid.uuid4(),
            input_price_per_million=Decimal("1"),
            output_price_per_million=Decimal("1"),
        )


def test_estimate_and_reservation_are_conservative(db_session: Session) -> None:
    provider = create_provider(db_session)
    model = create_model(db_session, provider, model_name="priced-model")
    price = configure_model_price(
        db_session,
        model_id=model.id,
        input_price_per_million=Decimal("100"),
        output_price_per_million=Decimal("200"),
    )

    estimated = estimate_input_tokens(["hello world"])
    reservation = calculate_reservation(
        price, estimated_input_tokens=estimated, max_output_tokens=8
    )

    assert estimated >= len("hello world") // 4
    from app.core.config import settings as _settings

    buffered_output = int(Decimal("8") * Decimal(str(_settings.reservation_buffer))) + 16
    expected = (
        (
            Decimal(estimated) * Decimal("100")
            + Decimal(buffered_output) * Decimal("200")
        )
        / Decimal("1000000")
        * Decimal("1.20")
    ).quantize(MONEY_QUANTUM)
    assert reservation == expected


def test_settlement_can_join_a_caller_transaction(db_session: Session) -> None:
    tenant, wallet = _wallet_with_balance(db_session)
    reserve(
        db_session,
        tenant_id=tenant.id,
        amount=Decimal("60"),
        gateway_request_id="gw-atomic",
    )

    first = settle(
        db_session,
        tenant_id=tenant.id,
        gateway_request_id="gw-atomic",
        charge=Decimal("10"),
        commit=False,
    )
    db_session.commit()
    second = settle(
        db_session,
        tenant_id=tenant.id,
        gateway_request_id="gw-atomic",
        charge=Decimal("10"),
    )

    db_session.refresh(wallet)
    assert first.settlement_transaction_id == second.settlement_transaction_id
    assert wallet.balance == Decimal("90")
    assert wallet.reserved_balance == Decimal("0")


def test_settlement_rollback_restores_wallet_and_reservation(
    db_session: Session,
) -> None:
    tenant, wallet = _wallet_with_balance(db_session)
    reserve(
        db_session,
        tenant_id=tenant.id,
        amount=Decimal("60"),
        gateway_request_id="gw-rollback",
    )

    settle(
        db_session,
        tenant_id=tenant.id,
        gateway_request_id="gw-rollback",
        charge=Decimal("10"),
        commit=False,
    )
    db_session.rollback()

    db_session.refresh(wallet)
    assert wallet.balance == Decimal("100")
    assert wallet.reserved_balance == Decimal("60")
    assert (
        db_session.scalar(
            select(func.count())
            .select_from(Transaction)
            .where(Transaction.transaction_type == TransactionType.SETTLEMENT)
        )
        == 0
    )
