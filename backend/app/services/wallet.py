"""Prepaid wallet ledger operations.

Money is Decimal at 6 dp. Wallet mutations lock the wallet row
(``SELECT ... FOR UPDATE``) and are idempotent through the unique
``(tenant_id, idempotency_key)`` ledger constraint. No transaction is held
while a provider request runs: callers reserve, commit, call, then settle.

Ledger semantics: ``balance_before``/``balance_after`` are *available* balances
(total minus reserved) before/after that operation.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    ApiRequest,
    Transaction,
    User,
    UserRole,
    TransactionStatus,
    TransactionType,
    Wallet,
    WalletStatus,
)
from app.services.pricing import MONEY_QUANTUM


class WalletError(Exception):
    pass


class WalletNotFound(WalletError):
    pass


class WalletInactive(WalletError):
    pass


class InsufficientBalance(WalletError):
    pass


class ReservationNotFound(WalletError):
    pass


class SettlementExceedsReservation(WalletError):
    pass


class SpendCapExceeded(WalletError):
    """A configured spend cap would be exceeded by this reservation."""

    def __init__(self, message: str, *, cap_kind: str) -> None:
        super().__init__(message)
        self.cap_kind = cap_kind


IST = ZoneInfo("Asia/Kolkata")


def spend_period_bounds(now: datetime | None = None) -> tuple[datetime, datetime, str, str]:
    """(day_start, month_start, day_label, month_label) in IST calendar terms."""
    moment = (now or datetime.now(timezone.utc)).astimezone(IST)
    day_start = moment.replace(hour=0, minute=0, second=0, microsecond=0)
    month_start = day_start.replace(day=1)
    return (
        day_start.astimezone(timezone.utc),
        month_start.astimezone(timezone.utc),
        day_start.strftime("%Y-%m-%d"),
        month_start.strftime("%Y-%m"),
    )


def key_spend_totals(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    api_key_id: uuid.UUID,
    now: datetime | None = None,
) -> dict:
    """Settled charges + in-flight holds for caps (IST day/month periods).

    Holds are pending RESERVATION ledger rows joined to their API request
    (by gateway request id), so concurrent in-flight requests count
    against caps exactly like settled spend.
    """
    day_start, month_start, _day_label, _month_label = spend_period_bounds(now)

    def _settled(start: datetime, *, by_key: bool) -> Decimal:
        stmt = select(func.coalesce(func.sum(ApiRequest.developer_charge), 0)).where(
            ApiRequest.tenant_id == tenant_id,
            ApiRequest.billing_status == "settled",
            ApiRequest.created_at >= start,
        )
        if by_key:
            stmt = stmt.where(ApiRequest.api_key_id == api_key_id)
        return Decimal(session.execute(stmt).scalar() or 0)

    def _pending(*, by_key: bool) -> Decimal:
        # Tenant holds: pending reservations directly (no join needed).
        # Key holds: reservations joined to this key's requests PLUS
        # unclaimed holds (reservations whose API request row is not
        # written yet — non-streaming flow). Counting unclaimed holds
        # against every key is conservative: caps may reject slightly
        # early under concurrency but can never overshoot.
        if not by_key:
            stmt = select(func.coalesce(func.sum(Transaction.amount), 0)).where(
                Transaction.tenant_id == tenant_id,
                Transaction.transaction_type == TransactionType.RESERVATION,
                Transaction.status == TransactionStatus.PENDING,
            )
            return Decimal(session.execute(stmt).scalar() or 0)
        joined_stmt = (
            select(func.coalesce(func.sum(Transaction.amount), 0))
            .select_from(Transaction)
            .join(
                ApiRequest,
                ApiRequest.request_id == Transaction.reference_id,
            )
            .where(
                Transaction.tenant_id == tenant_id,
                Transaction.transaction_type == TransactionType.RESERVATION,
                Transaction.status == TransactionStatus.PENDING,
                ApiRequest.api_key_id == api_key_id,
            )
        )
        unclaimed_stmt = select(
            func.coalesce(func.sum(Transaction.amount), 0)
        ).where(
            Transaction.tenant_id == tenant_id,
            Transaction.transaction_type == TransactionType.RESERVATION,
            Transaction.status == TransactionStatus.PENDING,
            Transaction.reference_id.not_in(
                select(ApiRequest.request_id).where(
                    ApiRequest.tenant_id == tenant_id
                )
            ),
        )
        return Decimal(session.execute(joined_stmt).scalar() or 0) + Decimal(
            session.execute(unclaimed_stmt).scalar() or 0
        )

    return {
        "key_today_settled": _settled(day_start, by_key=True),
        "key_month_settled": _settled(month_start, by_key=True),
        "key_pending": _pending(by_key=True),
        "tenant_month_settled": _settled(month_start, by_key=False),
        "tenant_pending": _pending(by_key=False),
    }


@dataclass(frozen=True)
class SettlementOutcome:
    charge: Decimal
    released: Decimal
    settlement_transaction_id: uuid.UUID | None
    release_transaction_id: uuid.UUID | None


def _money(value: Decimal) -> Decimal:
    return Decimal(value).quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP)


def _available(wallet: Wallet) -> Decimal:
    return _money(wallet.balance - wallet.reserved_balance)


def _existing_transaction(
    session: Session, tenant_id: uuid.UUID, key: str
) -> Transaction | None:
    return session.scalar(
        select(Transaction).where(
            Transaction.tenant_id == tenant_id,
            Transaction.idempotency_key == key,
        )
    )


def _lock_wallet(session: Session, tenant_id: uuid.UUID) -> Wallet:
    wallet = session.scalar(
        select(Wallet).where(Wallet.tenant_id == tenant_id).with_for_update()
    )
    if wallet is None:
        raise WalletNotFound(f"No wallet for tenant {tenant_id}")
    if wallet.status is not WalletStatus.ACTIVE:
        raise WalletInactive(f"Wallet {wallet.id} is {wallet.status}")
    return wallet


def is_operator_workspace(session: Session, tenant_id: uuid.UUID) -> bool:
    """True when a platform super admin belongs to this workspace.

    Super admins cannot be created through public registration, so this is
    only ever the platform owner's own workspace.
    """
    return (
        session.scalar(
            select(User.id)
            .where(User.tenant_id == tenant_id, User.role == UserRole.SUPER_ADMIN)
            .limit(1)
        )
        is not None
    )


def _cover_operator_shortfall(
    session: Session,
    wallet: Wallet,
    *,
    tenant_id: uuid.UUID,
    shortfall: Decimal,
    operation_id: str,
) -> bool:
    """Owner test allowance: fund the operator's own workspace on demand.

    The platform owner tests with their upstream (Top Billing) credits, so
    their site wallet should never block a test request. The top-up is a
    normal, labelled ledger credit, so usage and reconciliation stay exact.
    Customer workspaces are never touched.
    """
    shortfall = _money(shortfall)
    if shortfall <= 0 or not is_operator_workspace(session, tenant_id):
        return False
    key = f"credit:{operation_id}"
    if _existing_transaction(session, tenant_id, key) is not None:
        return False
    available_before = _available(wallet)
    wallet.balance = _money(wallet.balance + shortfall)
    session.add(
        Transaction(
            tenant_id=tenant_id,
            wallet_id=wallet.id,
            transaction_type=TransactionType.CREDIT,
            amount=shortfall,
            balance_before=available_before,
            balance_after=_money(available_before + shortfall),
            status=TransactionStatus.COMPLETED,
            reference_id=operation_id,
            idempotency_key=key,
            description="Credit: owner test allowance (paid from upstream provider credits)",
        )
    )
    session.flush()
    return True


def lock_wallet(session: Session, tenant_id: uuid.UUID) -> Wallet:
    """Lock the tenant wallet for a caller-owned transaction.

    Used by administrative flows that must acquire the wallet and request
    locks in the same order as gateway billing (wallet first, request second).
    """
    return _lock_wallet(session, tenant_id)


def ensure_wallet(
    session: Session, tenant_id: uuid.UUID, *, commit: bool = True
) -> Wallet:
    """Return the tenant wallet, creating a zero-balance one if absent."""
    wallet = session.scalar(select(Wallet).where(Wallet.tenant_id == tenant_id))
    if wallet is not None:
        return wallet

    wallet = Wallet(
        tenant_id=tenant_id,
        balance=Decimal("0"),
        reserved_balance=Decimal("0"),
        currency="INR",
        status=WalletStatus.ACTIVE,
    )
    session.add(wallet)
    if commit:
        session.commit()
        session.refresh(wallet)
    else:
        session.flush()
    return wallet


def get_wallet(session: Session, tenant_id: uuid.UUID) -> Wallet:
    wallet = session.scalar(select(Wallet).where(Wallet.tenant_id == tenant_id))
    if wallet is None:
        raise WalletNotFound(f"No wallet for tenant {tenant_id}")
    return wallet


def spend_warning_header(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    api_key_id: uuid.UUID,
    daily_spend_cap: Decimal | None = None,
    monthly_spend_cap: Decimal | None = None,
    tenant_monthly_spend_cap: Decimal | None = None,
) -> str | None:
    """Return an ``x-spend-warning`` value when a cap is at/over the
    configured warning ratio, else None. Format: ``key_daily=84%,...``.

    Pending holds (including not-yet-rowed non-streaming reservations)
    are counted conservatively by `key_spend_totals`.
    """
    if daily_spend_cap is None and monthly_spend_cap is None and tenant_monthly_spend_cap is None:
        return None
    from app.core.config import settings

    totals = key_spend_totals(session, tenant_id=tenant_id, api_key_id=api_key_id)
    checks = [
        ("key_daily", daily_spend_cap, totals["key_today_settled"] + totals["key_pending"]),
        ("key_monthly", monthly_spend_cap, totals["key_month_settled"] + totals["key_pending"]),
        (
            "project_monthly",
            tenant_monthly_spend_cap,
            totals["tenant_month_settled"] + totals["tenant_pending"],
        ),
    ]
    parts = []
    for name, cap, spent in checks:
        if cap is not None and cap > 0:
            ratio = spent / cap
            if ratio >= Decimal(str(settings.spend_warning_ratio)):
                parts.append(f"{name}={int(ratio * 100)}%")
    return ",".join(parts) if parts else None


def reserve(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    amount: Decimal,
    gateway_request_id: str,
    api_key_id: uuid.UUID | None = None,
    daily_spend_cap: Decimal | None = None,
    monthly_spend_cap: Decimal | None = None,
    tenant_monthly_spend_cap: Decimal | None = None,
) -> Transaction:
    """Atomically hold funds for one gateway request.

    Optional spend caps are enforced inside the wallet lock using
    settled + in-flight hold totals, so concurrent requests cannot
    overshoot a cap together.
    """
    amount = _money(amount)
    if amount <= 0:
        raise ValueError("reservation amount must be positive")

    key = f"reserve:{gateway_request_id}"
    existing = _existing_transaction(session, tenant_id, key)
    if existing is not None:
        return existing

    wallet = _lock_wallet(session, tenant_id)
    available = _available(wallet)
    if available < amount and _cover_operator_shortfall(
        session,
        wallet,
        tenant_id=tenant_id,
        shortfall=amount - available,
        operation_id=f"owner-allowance:{gateway_request_id}",
    ):
        available = _available(wallet)
    if available < amount:
        session.rollback()
        raise InsufficientBalance(
            f"Available balance {available} is below the required reservation {amount}"
        )

    if api_key_id is not None and (
        daily_spend_cap is not None
        or monthly_spend_cap is not None
        or tenant_monthly_spend_cap is not None
    ):
        totals = key_spend_totals(
            session, tenant_id=tenant_id, api_key_id=api_key_id
        )
        checks = [
            ("daily", daily_spend_cap, totals["key_today_settled"] + totals["key_pending"]),
            ("monthly", monthly_spend_cap, totals["key_month_settled"] + totals["key_pending"]),
            (
                "tenant_monthly",
                tenant_monthly_spend_cap,
                totals["tenant_month_settled"] + totals["tenant_pending"],
            ),
        ]
        for cap_kind, cap, spent in checks:
            if cap is not None and spent + amount > cap:
                session.rollback()
                raise SpendCapExceeded(
                    f"{cap_kind} spend cap {cap} would be exceeded "
                    f"(already committed {spent}, reservation {amount})",
                    cap_kind=cap_kind,
                )

    wallet.reserved_balance = _money(wallet.reserved_balance + amount)
    transaction = Transaction(
        tenant_id=tenant_id,
        wallet_id=wallet.id,
        transaction_type=TransactionType.RESERVATION,
        amount=amount,
        balance_before=available,
        balance_after=_money(available - amount),
        status=TransactionStatus.PENDING,
        reference_id=gateway_request_id,
        idempotency_key=key,
        description=f"Reservation for gateway request {gateway_request_id}",
    )
    session.add(transaction)

    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        existing = _existing_transaction(session, tenant_id, key)
        if existing is not None:
            return existing
        raise

    session.refresh(transaction)
    session.refresh(wallet)
    return transaction


def settle(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    gateway_request_id: str,
    charge: Decimal,
    pricing_version: int | None = None,
    commit: bool = True,
) -> SettlementOutcome:
    """Apply the actual charge against a reservation and release the rest.

    ``commit=False`` leaves the wallet and ledger changes pending so the caller
    can commit them together with request/usage rows in one transaction. The
    caller is then responsible for commit/rollback.
    """
    charge = _money(charge)
    if charge < 0:
        raise ValueError("charge must be non-negative")

    settlement_key = f"settle:{gateway_request_id}"
    existing = _existing_transaction(session, tenant_id, settlement_key)
    if existing is not None:
        return SettlementOutcome(
            charge=existing.amount,
            released=Decimal("0"),
            settlement_transaction_id=existing.id,
            release_transaction_id=None,
        )

    wallet = _lock_wallet(session, tenant_id)
    reservation = _existing_transaction(
        session, tenant_id, f"reserve:{gateway_request_id}"
    )
    if reservation is None:
        raise ReservationNotFound(
            f"No reservation for gateway request {gateway_request_id}"
        )

    reserved = _money(reservation.amount)
    overrun = _money(charge - reserved) if charge > reserved else Decimal("0")
    if overrun > 0 and _available(wallet) < overrun:
        _cover_operator_shortfall(
            session,
            wallet,
            tenant_id=tenant_id,
            shortfall=overrun - _available(wallet),
            operation_id=f"owner-allowance:settle:{gateway_request_id}",
        )
    if overrun > 0 and _available(wallet) < overrun:
        if commit:
            session.rollback()
        error = SettlementExceedsReservation(
            f"Charge {charge} exceeds reserved {reserved} and the available "
            f"balance cannot cover the {overrun} shortfall"
        )
        error.charge = charge  # type: ignore[attr-defined]
        error.reserved = reserved  # type: ignore[attr-defined]
        error.shortfall = overrun  # type: ignore[attr-defined]
        raise error

    available_before = _available(wallet)
    wallet.balance = _money(wallet.balance - charge)
    # Release the whole hold; the overrun (if any) came from available funds.
    wallet.reserved_balance = _money(wallet.reserved_balance - reserved)

    settlement_transaction: Transaction | None = None
    if charge > 0:
        settlement_transaction = Transaction(
            tenant_id=tenant_id,
            wallet_id=wallet.id,
            transaction_type=TransactionType.SETTLEMENT,
            amount=charge,
            balance_before=available_before,
            balance_after=_available(wallet),
            status=TransactionStatus.COMPLETED,
            reference_id=gateway_request_id,
            idempotency_key=settlement_key,
            description=(
                f"Settlement for gateway request {gateway_request_id}"
                + (f" (pricing v{pricing_version})" if pricing_version else "")
            ),
        )
        session.add(settlement_transaction)

    remaining = _money(reserved - charge)
    release_transaction: Transaction | None = None
    if remaining > 0:
        release_transaction = Transaction(
            tenant_id=tenant_id,
            wallet_id=wallet.id,
            transaction_type=TransactionType.RELEASE,
            amount=remaining,
            balance_before=available_before,
            balance_after=_money(available_before + remaining),
            status=TransactionStatus.COMPLETED,
            reference_id=gateway_request_id,
            idempotency_key=f"release:{gateway_request_id}",
            description="Unused reservation released",
        )
        session.add(release_transaction)

    reservation.status = TransactionStatus.COMPLETED

    if commit:
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            existing = _existing_transaction(
                session, tenant_id, settlement_key
            )
            if existing is not None:
                return SettlementOutcome(
                    charge=existing.amount,
                    released=Decimal("0"),
                    settlement_transaction_id=existing.id,
                    release_transaction_id=None,
                )
            raise
    else:
        # Errors propagate to the caller, which owns the transaction.
        session.flush()

    return SettlementOutcome(
        charge=charge,
        released=remaining,
        settlement_transaction_id=(
            settlement_transaction.id if settlement_transaction else None
        ),
        release_transaction_id=(
            release_transaction.id if release_transaction else None
        ),
    )


def release(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    gateway_request_id: str,
    reason: str = "Reservation released",
    commit: bool = True,
) -> Transaction | None:
    """Return a reservation to available funds (no charge).

    ``commit=False`` leaves the wallet, reservation and ledger changes pending
    so the caller can commit them together with request/audit rows. The caller
    is then responsible for commit/rollback.
    """
    key = f"release:{gateway_request_id}"
    existing = _existing_transaction(session, tenant_id, key)
    if existing is not None:
        return existing

    wallet = _lock_wallet(session, tenant_id)
    reservation = _existing_transaction(
        session, tenant_id, f"reserve:{gateway_request_id}"
    )
    if reservation is None:
        if commit:
            session.rollback()
        return None
    if (
        _existing_transaction(
            session, tenant_id, f"settle:{gateway_request_id}"
        )
        is not None
    ):
        if commit:
            session.rollback()
        return None

    available_before = _available(wallet)
    amount = _money(reservation.amount)
    wallet.reserved_balance = _money(wallet.reserved_balance - amount)
    reservation.status = TransactionStatus.COMPLETED

    transaction = Transaction(
        tenant_id=tenant_id,
        wallet_id=wallet.id,
        transaction_type=TransactionType.RELEASE,
        amount=amount,
        balance_before=available_before,
        balance_after=_money(available_before + amount),
        status=TransactionStatus.COMPLETED,
        reference_id=gateway_request_id,
        idempotency_key=key,
        description=reason,
    )
    session.add(transaction)

    if commit:
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            existing = _existing_transaction(session, tenant_id, key)
            if existing is not None:
                return existing
            raise
        session.refresh(transaction)
    else:
        # Errors propagate to the caller, which owns the transaction.
        session.flush()
    return transaction


def credit(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    amount: Decimal,
    reason: str,
    operation_id: str,
    actor: str | None = None,
    commit: bool = True,
) -> Transaction:
    """Administrator credit with an idempotency key and mandatory reason.

    ``actor`` (administrator identity) is recorded in the ledger
    description for auditability. ``commit=False`` leaves the wallet and
    ledger changes pending so the caller can commit them with related
    rows (e.g. a payment order) in one transaction.
    """
    amount = _money(amount)
    if amount <= 0:
        raise ValueError("credit amount must be positive")

    key = f"credit:{operation_id}"
    existing = _existing_transaction(session, tenant_id, key)
    if existing is not None:
        return existing

    wallet = _lock_wallet(session, tenant_id)
    available_before = _available(wallet)
    wallet.balance = _money(wallet.balance + amount)

    transaction = Transaction(
        tenant_id=tenant_id,
        wallet_id=wallet.id,
        transaction_type=TransactionType.CREDIT,
        amount=amount,
        balance_before=available_before,
        balance_after=_money(available_before + amount),
        status=TransactionStatus.COMPLETED,
        reference_id=operation_id,
        idempotency_key=key,
        description=f"Credit: {reason}" + (f" [by {actor}]" if actor else ""),
    )
    session.add(transaction)
    if commit:
        try:
            session.commit()
        except IntegrityError:
            # A concurrent duplicate committed first; return its ledger row
            # instead of surfacing a raw unique-violation to the caller.
            session.rollback()
            existing = _existing_transaction(session, tenant_id, key)
            if existing is not None:
                return existing
            raise
        session.refresh(transaction)
    else:
        session.flush()
    return transaction


def adjust(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    amount: Decimal,
    reason: str,
    operation_id: str,
    actor: str | None = None,
) -> Transaction:
    """Administrator adjustment. Positive credits, negative debits.

    ``actor`` (administrator identity) is recorded in the ledger
    description for auditability.
    """
    amount = _money(amount)
    if amount == 0:
        raise ValueError("adjustment amount must be non-zero")

    key = f"adjust:{operation_id}"
    existing = _existing_transaction(session, tenant_id, key)
    if existing is not None:
        return existing

    wallet = _lock_wallet(session, tenant_id)
    available_before = _available(wallet)

    if amount > 0:
        wallet.balance = _money(wallet.balance + amount)
        transaction_type = TransactionType.CREDIT
        balance_after = _money(available_before + amount)
    else:
        debit = -amount
        if available_before < debit:
            session.rollback()
            raise InsufficientBalance(
                f"Available balance {available_before} is below the adjustment {debit}"
            )
        wallet.balance = _money(wallet.balance - debit)
        transaction_type = TransactionType.DEBIT
        balance_after = _money(available_before - debit)

    transaction = Transaction(
        tenant_id=tenant_id,
        wallet_id=wallet.id,
        transaction_type=transaction_type,
        amount=abs(amount),
        balance_before=available_before,
        balance_after=balance_after,
        status=TransactionStatus.COMPLETED,
        reference_id=operation_id,
        idempotency_key=key,
        description=f"Adjustment: {reason}" + (f" [by {actor}]" if actor else ""),
    )
    session.add(transaction)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        existing = _existing_transaction(session, tenant_id, key)
        if existing is not None:
            return existing
        raise
    session.refresh(transaction)
    return transaction


def list_transactions(
    session: Session,
    tenant_id: uuid.UUID,
    *,
    limit: int = 50,
    offset: int = 0,
    transaction_type: TransactionType | None = None,
) -> list[Transaction]:
    stmt = (
        select(Transaction)
        .where(Transaction.tenant_id == tenant_id)
        .order_by(Transaction.created_at.desc(), Transaction.id.desc())
        .limit(limit)
        .offset(offset)
    )
    if transaction_type is not None:
        stmt = stmt.where(Transaction.transaction_type == transaction_type)
    return list(session.scalars(stmt).all())
