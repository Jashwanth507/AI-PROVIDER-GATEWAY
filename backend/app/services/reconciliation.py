"""Safe administrative reconciliation for uncertain wallet billing.

Only three outcomes are possible:

* ``settle``  - a trusted provider usage record already exists and the exact
  historical price version is available. The charge is recalculated with the
  Decimal pricing service and must fit inside the original reservation.
* ``release`` - objective request metadata proves the provider rejected the
  request before producing a billable response. The administrator must supply a
  reason and an evidence reference.
* ``keep_pending`` - no financial change. The reservation and
  ``reconciliation_required`` status are preserved.

There is deliberately no API for typing token counts: usage is read from the
``usage_records`` table, which is written by the gateway/provider-log ingestion
path. A missing row means "usage unknown", never zero.

Audit entries are appended to ``api_requests.routing_metadata`` under
``reconciliation_actions``. No schema change is required.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.auth.context import UserContext
from app.models import (
    ApiRequest,
    Model,
    ModelPrice,
    Transaction,
    TransactionStatus,
    TransactionType,
    UsageRecord,
    Wallet,
)
from app.services import wallet as wallet_service
from app.services.pricing import (
    calculate_developer_charge,
    get_price_version,
)
from app.services.wallet import (
    SettlementExceedsReservation,
    WalletError,
    WalletInactive,
    WalletNotFound,
)

logger = logging.getLogger(__name__)

AUDIT_KEY = "reconciliation_actions"
RECONCILIATION_STATUS = "reconciliation_required"

# Errors that objectively mean the provider rejected the request before it
# could produce a billable completion. Timeouts, 5xx responses, interrupted
# streams and settlement failures are intentionally absent.
_CONFIRMED_REJECTION_ERRORS = frozenset(
    {
        "ProviderInvalidRequest",
        "ProviderModelNotFound",
        "ProviderAuthenticationError",
        "ProviderNotConfigured",
        "ProviderRateLimitError",
        "StreamingNotSupported",
        "ModelNotAvailable",
        "NoEligibleProvider",
    }
)


class ReconciliationError(Exception):
    """Base class for client-safe reconciliation failures."""

    http_status = 409
    code = "reconciliation_error"


class RequestNotFound(ReconciliationError):
    http_status = 404
    code = "request_not_found"


class AmbiguousRequest(ReconciliationError):
    http_status = 409
    code = "ambiguous_request_id"


class NotReconcilable(ReconciliationError):
    http_status = 409
    code = "not_reconcilable"


class ReconciliationConflict(ReconciliationError):
    http_status = 409
    code = "reconciliation_conflict"


class UsageNotAvailable(ReconciliationError):
    http_status = 409
    code = "usage_not_available"


class UsageVerificationFailed(ReconciliationError):
    http_status = 409
    code = "usage_verification_failed"


class PricingNotAvailable(ReconciliationError):
    http_status = 409
    code = "pricing_not_available"


class ChargeExceedsReservation(ReconciliationError):
    http_status = 409
    code = "charge_exceeds_reservation"


class UnsafeRelease(ReconciliationError):
    http_status = 409
    code = "release_evidence_insufficient"


class ReconciliationCommitFailed(ReconciliationError):
    http_status = 503
    code = "reconciliation_commit_failed"


@dataclass(frozen=True)
class ReconciliationInspection:
    request: ApiRequest
    wallet: Wallet | None
    reservation: Transaction | None
    settlement: Transaction | None
    release: Transaction | None
    usage: UsageRecord | None
    price: ModelPrice | None
    calculated_input_cost: Decimal | None
    calculated_output_cost: Decimal | None
    calculated_charge: Decimal | None
    settlement_issue: str | None
    release_issue: str | None
    reconciliation_reason: str | None

    @property
    def reservation_outstanding(self) -> bool:
        return (
            self.reservation is not None
            and self.reservation.status is TransactionStatus.PENDING
            and self.settlement is None
            and self.release is None
        )

    @property
    def settlement_allowed(self) -> bool:
        return (
            self.request.billing_status == RECONCILIATION_STATUS
            and self.reservation_outstanding
            and self.settlement_issue is None
        )

    @property
    def release_allowed(self) -> bool:
        return (
            self.request.billing_status == RECONCILIATION_STATUS
            and self.reservation_outstanding
            and self.release_issue is None
        )

    @property
    def audit_entries(self) -> list[dict[str, Any]]:
        return _audit_entries(self.request)


@dataclass(frozen=True)
class ReconciliationResult:
    action: str
    billing_status: str
    idempotent: bool
    ledger_reference: uuid.UUID | None
    message: str


def inspect_request(
    session: Session, gateway_request_id: str
) -> ReconciliationInspection:
    """Read-only reconciliation view. Never mutates financial state."""
    request = _load_request(session, gateway_request_id)
    wallet = session.scalar(
        select(Wallet).where(Wallet.tenant_id == request.tenant_id)
    )
    return _build_inspection(session, request, wallet=wallet)


def settle_request(
    session: Session,
    *,
    gateway_request_id: str,
    admin: UserContext,
    reason: str,
    expected_usage_record_id: uuid.UUID,
    confirm: bool = False,
    note: str | None = None,
) -> ReconciliationResult:
    """Settle using a pre-existing trusted usage record.

    No token counts are accepted from the caller. The exact historical price
    version is reloaded and the charge is recalculated with Decimal math.
    """
    _require_confirmation(confirm)
    reason = _clean_text(reason, field="reason")
    note = _clean_optional(note, field="note")

    unlocked = _load_request(session, gateway_request_id)
    wallet = _lock_wallet(session, unlocked.tenant_id)
    request = _load_request(session, gateway_request_id, lock=True)
    inspection = _build_inspection(
        session, request, wallet=wallet, lock_usage=True
    )

    if request.billing_status == "settled":
        if (
            inspection.usage is not None
            and inspection.usage.id != expected_usage_record_id
        ):
            raise UsageVerificationFailed(
                "The expected trusted usage record does not match the usage "
                "on file."
            )
        return _existing_settlement_result(inspection)

    if request.billing_status == "released":
        raise ReconciliationConflict(
            "The request has already been released; it cannot be settled."
        )

    if request.billing_status != RECONCILIATION_STATUS:
        raise NotReconcilable(
            f"Request is not awaiting reconciliation (status={request.billing_status!r})."
        )

    # A committed settlement ledger may exist while the request update was
    # lost in an ambiguous commit. Finalize it without creating a new charge.
    if inspection.settlement is not None:
        try:
            if inspection.usage is None:
                raise UsageNotAvailable(
                    inspection.settlement_issue
                    or "Authoritative provider usage is not available."
                )
            if inspection.usage.id != expected_usage_record_id:
                raise UsageVerificationFailed(
                    "The expected trusted usage record does not match the "
                    "usage on file."
                )
            _validate_settlement_assessment(inspection)
            _apply_settlement(
                request,
                inspection,
                settlement_id=inspection.settlement.id,
            )
            _append_audit(
                request,
                action="settle",
                admin=admin,
                reason=reason,
                evidence=None,
                note=note,
                previous_status=RECONCILIATION_STATUS,
                resulting_status="settled",
                ledger_reference=inspection.settlement.id,
                usage_record_id=inspection.usage.id if inspection.usage else None,
            )
            session.commit()
        except ReconciliationError:
            session.rollback()
            raise
        except SQLAlchemyError:
            session.rollback()
            logger.exception(
                "Settlement finalization commit failed (gateway_request_id=%s)",
                gateway_request_id,
            )
            return _recover_after_commit_failure(
                session,
                action="settle",
                gateway_request_id=gateway_request_id,
                tenant_id=request.tenant_id,
                admin=admin,
                reason=reason,
            )
        return ReconciliationResult(
            action="settle",
            billing_status="settled",
            idempotent=True,
            ledger_reference=inspection.settlement.id,
            message=(
                "Existing settlement ledger entry confirmed; request finalized "
                "without a second charge."
            ),
        )

    if inspection.release is not None:
        if _is_zero_charge_finalization(inspection, expected_usage_record_id):
            try:
                _validate_settlement_assessment(inspection)
                _apply_settlement(
                    request,
                    inspection,
                    settlement_id=None,
                )
                _append_audit(
                    request,
                    action="settle",
                    admin=admin,
                    reason=reason,
                    evidence=None,
                    note=note,
                    previous_status=RECONCILIATION_STATUS,
                    resulting_status="settled",
                    ledger_reference=inspection.release.id,
                    usage_record_id=inspection.usage.id,
                )
                session.commit()
            except ReconciliationError:
                session.rollback()
                raise
            except SQLAlchemyError:
                session.rollback()
                logger.exception(
                    "Zero-charge settlement finalization failed "
                    "(gateway_request_id=%s)",
                    gateway_request_id,
                )
                return _recover_after_commit_failure(
                    session,
                    action="settle",
                    gateway_request_id=gateway_request_id,
                    tenant_id=request.tenant_id,
                    admin=admin,
                    reason=reason,
                )
            return ReconciliationResult(
                action="settle",
                billing_status="settled",
                idempotent=True,
                ledger_reference=inspection.release.id,
                message=(
                    "Existing zero-charge settlement confirmed; the reservation "
                    "was already released and no charge was made."
                ),
            )
        raise ReconciliationConflict(
            "A release ledger entry already exists; settlement is not allowed."
        )

    _validate_settlement_assessment(inspection)

    if inspection.usage is None or inspection.usage.id != expected_usage_record_id:
        raise UsageVerificationFailed(
            "The expected trusted usage record does not match the usage on file."
        )

    settlement_id: uuid.UUID | None = None
    release_id: uuid.UUID | None = None
    try:
        outcome = wallet_service.settle(
            session,
            tenant_id=request.tenant_id,
            gateway_request_id=gateway_request_id,
            charge=inspection.calculated_charge,
            pricing_version=inspection.price.version,
            commit=False,
        )
        settlement_id = outcome.settlement_transaction_id
        release_id = outcome.release_transaction_id
        _apply_settlement(
            request,
            inspection,
            settlement_id=settlement_id,
        )
        _append_audit(
            request,
            action="settle",
            admin=admin,
            reason=reason,
            evidence=None,
            note=note,
            previous_status=RECONCILIATION_STATUS,
            resulting_status="settled",
            ledger_reference=settlement_id or release_id,
            usage_record_id=(
                inspection.usage.id if inspection.usage else None
            ),
        )
        session.commit()
    except SettlementExceedsReservation as exc:
        session.rollback()
        raise ChargeExceedsReservation(
            "The calculated charge exceeds the authorized reservation."
        ) from exc
    except WalletError as exc:
        session.rollback()
        logger.warning(
            "Reconciliation settlement failed (gateway_request_id=%s)",
            gateway_request_id,
        )
        raise ReconciliationConflict(
            "The wallet settlement could not be applied."
        ) from exc
    except ReconciliationError:
        session.rollback()
        raise
    except SQLAlchemyError as exc:
        session.rollback()
        logger.exception(
            "Reconciliation settlement commit failed (gateway_request_id=%s)",
            gateway_request_id,
        )
        return _recover_after_commit_failure(
            session,
            action="settle",
            gateway_request_id=gateway_request_id,
            tenant_id=request.tenant_id,
            admin=admin,
            reason=reason,
        )

    return ReconciliationResult(
        action="settle",
        billing_status="settled",
        idempotent=False,
        ledger_reference=settlement_id or release_id,
        message="Settlement applied using verified provider usage.",
    )


def release_request(
    session: Session,
    *,
    gateway_request_id: str,
    admin: UserContext,
    reason: str,
    evidence: str,
    confirm: bool = False,
    note: str | None = None,
) -> ReconciliationResult:
    """Release a reservation only with objective non-billable evidence."""
    _require_confirmation(confirm)
    reason = _clean_text(reason, field="reason")
    evidence = _clean_text(evidence, field="evidence")
    note = _clean_optional(note, field="note")

    unlocked = _load_request(session, gateway_request_id)
    wallet = _lock_wallet(session, unlocked.tenant_id)
    request = _load_request(session, gateway_request_id, lock=True)
    inspection = _build_inspection(
        session, request, wallet=wallet, lock_usage=True
    )

    if request.billing_status == "settled":
        raise ReconciliationConflict(
            "The request is settled; its reservation cannot be released."
        )

    if request.billing_status == "released":
        return _existing_release_result(inspection)

    if request.billing_status != RECONCILIATION_STATUS:
        raise NotReconcilable(
            f"Request is not awaiting reconciliation (status={request.billing_status!r})."
        )

    if inspection.settlement is not None:
        raise ReconciliationConflict(
            "A settlement ledger entry exists; release is not allowed."
        )

    # A committed release ledger may exist while the request update was lost in
    # an ambiguous commit. Finalize the request without releasing twice.
    if inspection.release is not None:
        if inspection.usage is not None:
            raise ReconciliationConflict(
                "A release ledger exists but provider usage also exists; the "
                "request must stay pending for manual financial review."
            )
        try:
            _apply_release(request)
            _append_audit(
                request,
                action="release",
                admin=admin,
                reason=reason,
                evidence=evidence,
                note=note,
                previous_status=RECONCILIATION_STATUS,
                resulting_status="released",
                ledger_reference=inspection.release.id,
                usage_record_id=None,
            )
            session.commit()
        except ReconciliationError:
            session.rollback()
            raise
        except SQLAlchemyError:
            session.rollback()
            logger.exception(
                "Release finalization commit failed (gateway_request_id=%s)",
                gateway_request_id,
            )
            return _recover_after_commit_failure(
                session,
                action="release",
                gateway_request_id=gateway_request_id,
                tenant_id=request.tenant_id,
                admin=admin,
                reason=reason,
            )
        return ReconciliationResult(
            action="release",
            billing_status="released",
            idempotent=True,
            ledger_reference=inspection.release.id,
            message=(
                "Existing release ledger entry confirmed; request finalized "
                "without a second release."
            ),
        )

    if inspection.release_issue is not None:
        raise UnsafeRelease(inspection.release_issue)

    release_id: uuid.UUID | None = None
    try:
        transaction = wallet_service.release(
            session,
            tenant_id=request.tenant_id,
            gateway_request_id=gateway_request_id,
            reason=f"Admin reconciliation release: {reason}",
            commit=False,
        )
        if transaction is None:
            raise ReconciliationConflict(
                "The reservation is not outstanding and cannot be released."
            )
        release_id = transaction.id
        _apply_release(request)
        _append_audit(
            request,
            action="release",
            admin=admin,
            reason=reason,
            evidence=evidence,
            note=note,
            previous_status=RECONCILIATION_STATUS,
            resulting_status="released",
            ledger_reference=release_id,
            usage_record_id=None,
        )
        session.commit()
    except ReconciliationError:
        session.rollback()
        raise
    except WalletError as exc:
        session.rollback()
        logger.warning(
            "Reconciliation release failed (gateway_request_id=%s)",
            gateway_request_id,
        )
        raise ReconciliationConflict(
            "The reservation could not be released."
        ) from exc
    except SQLAlchemyError as exc:
        session.rollback()
        logger.exception(
            "Reconciliation release commit failed (gateway_request_id=%s)",
            gateway_request_id,
        )
        return _recover_after_commit_failure(
            session,
            action="release",
            gateway_request_id=gateway_request_id,
            tenant_id=request.tenant_id,
            admin=admin,
            reason=reason,
        )

    return ReconciliationResult(
        action="release",
        billing_status="released",
        idempotent=False,
        ledger_reference=release_id,
        message="Reservation released once; no charge was applied.",
    )


def keep_pending(
    session: Session,
    *,
    gateway_request_id: str,
    admin: UserContext,
    reason: str,
    note: str | None = None,
) -> ReconciliationResult:
    """Record a review without touching wallet, ledger or usage state."""
    reason = _clean_text(reason, field="reason")
    note = _clean_optional(note, field="note")

    request = _load_request(session, gateway_request_id, lock=True)
    if request.billing_status != RECONCILIATION_STATUS:
        raise NotReconcilable(
            f"Request is not awaiting reconciliation (status={request.billing_status!r})."
        )

    _append_audit(
        request,
        action="keep_pending",
        admin=admin,
        reason=reason,
        evidence=None,
        note=note,
        previous_status=RECONCILIATION_STATUS,
        resulting_status=RECONCILIATION_STATUS,
        ledger_reference=None,
        usage_record_id=None,
    )
    try:
        session.commit()
    except SQLAlchemyError:
        session.rollback()
        logger.exception(
            "Keep-pending audit commit failed (gateway_request_id=%s)",
            gateway_request_id,
        )
        raise ReconciliationCommitFailed(
            "The review note could not be saved; no financial change was made."
        )

    return ReconciliationResult(
        action="keep_pending",
        billing_status=RECONCILIATION_STATUS,
        idempotent=False,
        ledger_reference=None,
        message=(
            "Request kept pending. The reservation remains held; no settlement "
            "or release was performed."
        ),
    )


# ---------------------------------------------------------------------------
# Loading and assessment
# ---------------------------------------------------------------------------


def _load_request(
    session: Session, gateway_request_id: str, *, lock: bool = False
) -> ApiRequest:
    statement = (
        select(ApiRequest)
        .where(ApiRequest.request_id == gateway_request_id)
        .order_by(ApiRequest.created_at.desc())
        .limit(2)
    )
    if lock:
        # populate_existing: this session may already hold an (unlocked,
        # now stale) copy from _load_request(lock=False). Without it SQLAlchemy
        # returns the identity-mapped instance unrefreshed, and a later audit
        # append would overwrite routing_metadata committed by a concurrent
        # admin action that landed between the two loads. The row lock makes
        # the SELECT return the latest committed version; populate_existing
        # ensures the ORM object actually reflects it.
        statement = statement.with_for_update().execution_options(
            populate_existing=True
        )
    rows = list(session.scalars(statement).all())
    if not rows:
        raise RequestNotFound("No request with that gateway request id.")
    if len(rows) > 1:
        raise AmbiguousRequest(
            "More than one request row shares this gateway request id; "
            "financial action is refused."
        )
    return rows[0]


def _lock_wallet(session: Session, tenant_id: uuid.UUID) -> Wallet:
    try:
        return wallet_service.lock_wallet(session, tenant_id)
    except WalletNotFound as exc:
        raise ReconciliationConflict(
            "The tenant wallet does not exist."
        ) from exc
    except WalletInactive as exc:
        raise ReconciliationConflict(
            "The tenant wallet is not active."
        ) from exc


def _ledger_entry(
    session: Session, tenant_id: uuid.UUID, key: str
) -> Transaction | None:
    return session.scalar(
        select(Transaction).where(
            Transaction.tenant_id == tenant_id,
            Transaction.idempotency_key == key,
        )
    )


def _build_inspection(
    session: Session,
    request: ApiRequest,
    *,
    wallet: Wallet | None,
    lock_usage: bool = False,
) -> ReconciliationInspection:
    reservation = _ledger_entry(
        session, request.tenant_id, f"reserve:{request.request_id}"
    )
    settlement = _ledger_entry(
        session, request.tenant_id, f"settle:{request.request_id}"
    )
    release = _ledger_entry(
        session, request.tenant_id, f"release:{request.request_id}"
    )

    usage_statement = select(UsageRecord).where(
        UsageRecord.request_id == request.request_id
    )
    if lock_usage:
        usage_statement = usage_statement.with_for_update()
    usage = session.scalar(usage_statement)

    price: ModelPrice | None = None
    model: Model | None = None
    input_cost = output_cost = total_cost = None
    settlement_issue: str | None = None

    if usage is None:
        settlement_issue = (
            "Authoritative provider usage is not available in usage_records; "
            "settlement would require guessing usage."
        )
    else:
        (
            model,
            price,
            input_cost,
            output_cost,
            total_cost,
            settlement_issue,
        ) = _assess_usage(session, request, usage, wallet)

    if settlement_issue is None and total_cost is not None and reservation is not None:
        if total_cost > reservation.amount:
            settlement_issue = (
                "The calculated charge exceeds the authorized reservation "
                f"({total_cost} > {reservation.amount}); a separate overage "
                "policy is required."
            )
    if settlement_issue is None and settlement is None and release is None:
        if reservation is None:
            settlement_issue = (
                "No reservation ledger entry exists for this request."
            )
        elif reservation.status is not TransactionStatus.PENDING:
            settlement_issue = (
                "The reservation is not outstanding "
                f"(status={reservation.status.value}); settling again could "
                "release funds twice."
            )

    if settlement is not None and total_cost is not None:
        if settlement.amount != total_cost:
            settlement_issue = (
                "The existing settlement ledger amount does not match the "
                "recalculated charge."
            )

    release_issue = _release_blocker(
        request, reservation, settlement, release, usage
    )

    return ReconciliationInspection(
        request=request,
        wallet=wallet,
        reservation=reservation,
        settlement=settlement,
        release=release,
        usage=usage,
        price=price,
        calculated_input_cost=input_cost,
        calculated_output_cost=output_cost,
        calculated_charge=total_cost,
        settlement_issue=settlement_issue,
        release_issue=release_issue,
        reconciliation_reason=_reconciliation_reason(request, usage),
    )


def _assess_usage(
    session: Session,
    request: ApiRequest,
    usage: UsageRecord,
    wallet: Wallet | None,
) -> tuple[
    Model | None,
    ModelPrice | None,
    Decimal | None,
    Decimal | None,
    Decimal | None,
    str | None,
]:
    if usage.tenant_id != request.tenant_id:
        return _usage_rejected("The usage record belongs to a different tenant.")
    if usage.request_id != request.request_id:
        return _usage_rejected(
            "The usage record does not match the gateway request id."
        )
    if usage.api_key_id != request.api_key_id:
        return _usage_rejected(
            "The usage record was produced by a different API key."
        )
    if usage.model_id is None:
        return _usage_rejected(
            "The usage record has no catalogue model id, so its price cannot "
            "be verified."
        )

    model = session.get(Model, usage.model_id)
    if model is None:
        return _usage_rejected(
            "The usage record references a model that is not in the catalogue."
        )
    if not usage.model_name:
        return _usage_rejected(
            "The usage record has no model name to verify against the request."
        )
    if request.served_model is not None:
        if usage.model_name != request.served_model:
            return _usage_rejected(
                "The usage record model does not match the served model."
            )
    elif request.requested_model is not None:
        if usage.model_name != request.requested_model:
            return _usage_rejected(
                "The usage record model does not match the requested model."
            )

    if usage.provider_id is not None:
        if usage.provider_id != model.provider_id:
            return _usage_rejected(
                "The usage record provider does not match the catalogue model."
            )
    if (
        request.provider_name
        and usage.provider_name
        and usage.provider_name != request.provider_name
    ):
        return _usage_rejected(
            "The usage record provider does not match the request provider."
        )
    if (
        usage.provider_name
        and usage.provider_name != model.provider.provider_type
    ):
        return _usage_rejected(
            "The usage record provider does not match the catalogue model's "
            "provider."
        )
    if usage.provider_id is None and not usage.provider_name:
        return _usage_rejected(
            "The usage record has no provider identity to verify."
        )
    if (
        request.upstream_request_id
        and usage.upstream_request_id
        and usage.upstream_request_id != request.upstream_request_id
    ):
        return _usage_rejected(
            "The usage record upstream request id does not match the request."
        )

    if usage.pricing_version is None:
        return _usage_rejected(
            "The usage record has no pricing version; historical pricing "
            "cannot be verified."
        )
    if (
        request.pricing_version is not None
        and request.pricing_version != usage.pricing_version
    ):
        return _usage_rejected(
            "The usage record pricing version does not match the request."
        )

    price = get_price_version(session, model.id, usage.pricing_version)
    if price is None:
        return _usage_rejected(
            "The exact historical price version is not available."
        )

    if usage.currency is not None and usage.currency != price.currency:
        return _usage_rejected(
            "The usage record currency does not match the historical price."
        )
    if request.currency is not None and request.currency != price.currency:
        return _usage_rejected(
            "The request currency does not match the historical price."
        )
    if wallet is None:
        return _usage_rejected("The tenant wallet does not exist.")
    if wallet.currency != price.currency:
        return _usage_rejected(
            "The wallet currency does not match the historical price."
        )

    if usage.input_tokens < 0 or usage.output_tokens < 0:
        return _usage_rejected("Token counts must be non-negative.")
    if usage.total_tokens != usage.input_tokens + usage.output_tokens:
        return _usage_rejected(
            "The usage record total tokens do not equal input plus output."
        )

    input_cost, output_cost, total_cost = calculate_developer_charge(
        price,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
    )

    if (
        usage.input_cost is None
        and usage.output_cost is None
        and usage.total_cost is None
    ):
        pass
    elif (
        usage.input_cost is None
        or usage.output_cost is None
        or usage.total_cost is None
    ):
        return _usage_rejected(
            "The usage record has incomplete cost fields; refusing to "
            "overwrite a partially recorded history."
        )
    elif (
        usage.input_cost != input_cost
        or usage.output_cost != output_cost
        or usage.total_cost != total_cost
    ):
        return _usage_rejected(
            "The usage record's stored costs do not match the recalculated "
            "historical charge."
        )

    if (
        request.developer_charge is not None
        and request.developer_charge != total_cost
    ):
        return _usage_rejected(
            "The request developer charge does not match the recalculated "
            "historical charge."
        )

    return model, price, input_cost, output_cost, total_cost, None


def _usage_rejected(
    message: str,
) -> tuple[
    Model | None,
    ModelPrice | None,
    Decimal | None,
    Decimal | None,
    Decimal | None,
    str,
]:
    return None, None, None, None, None, message


def _release_blocker(
    request: ApiRequest,
    reservation: Transaction | None,
    settlement: Transaction | None,
    release: Transaction | None,
    usage: UsageRecord | None,
) -> str | None:
    if settlement is not None:
        return "A settlement exists; the reservation cannot be released."
    if release is not None:
        return "The reservation has already been released."
    if reservation is None:
        return "No reservation ledger entry exists for this request."
    if reservation.status is not TransactionStatus.PENDING:
        return "The reservation is not outstanding."
    if usage is not None:
        return (
            "A provider usage record exists; release could hide a billable "
            "request. Inspect and settle instead."
        )
    if request.upstream_request_id:
        return (
            "The provider returned an upstream request id, so acceptance "
            "cannot be ruled out."
        )
    if request.stream_status not in (None, "failed"):
        return (
            "The stream was interrupted or completed; provider acceptance is "
            "ambiguous."
        )
    if request.error_type not in _CONFIRMED_REJECTION_ERRORS:
        return (
            "The recorded error type does not prove the provider rejected the "
            "request before billing."
        )
    if 200 <= request.status_code < 300:
        return (
            "A successful (2xx) response cannot be treated as a confirmed "
            "non-billable request."
        )
    if request.developer_charge is not None or request.settlement_id is not None:
        return (
            "The request already carries charge or settlement fields."
        )
    return None


def _reconciliation_reason(
    request: ApiRequest, usage: UsageRecord | None
) -> str | None:
    if request.error_type:
        return request.error_type
    if request.stream_status == "interrupted":
        return "stream_interrupted"
    if request.stream_status == "completed" and usage is None:
        return "billing_finalization_failed"
    if usage is None:
        return "usage_not_available"
    return "billing_outcome_uncertain"


# ---------------------------------------------------------------------------
# Mutations and audit
# ---------------------------------------------------------------------------


def _is_zero_charge_finalization(
    inspection: ReconciliationInspection,
    expected_usage_record_id: uuid.UUID,
) -> bool:
    """Detect a committed zero-charge settlement awaiting request finalization.

    A zero-charge settlement creates only a full ``release`` ledger row, so it
    must not be mistaken for a standalone release. The trusted usage row, the
    recalculated zero charge and a release equal to the reservation are all
    required.
    """
    if inspection.usage is None or inspection.usage.id != expected_usage_record_id:
        return False
    if inspection.calculated_charge != Decimal("0"):
        return False
    if inspection.reservation is None or inspection.release is None:
        return False
    if inspection.release.transaction_type is not TransactionType.RELEASE:
        return False
    if inspection.release.status is not TransactionStatus.COMPLETED:
        return False
    if inspection.release.amount != inspection.reservation.amount:
        return False
    if inspection.request.developer_charge not in (None, Decimal("0")):
        return False
    if inspection.request.settlement_id is not None:
        return False
    return True


def _validate_settlement_assessment(
    inspection: ReconciliationInspection,
) -> None:
    if inspection.usage is None:
        raise UsageNotAvailable(
            inspection.settlement_issue
            or "Authoritative provider usage is not available."
        )
    if inspection.settlement_issue is not None:
        if "exceeds the authorized reservation" in inspection.settlement_issue:
            raise ChargeExceedsReservation(inspection.settlement_issue)
        if _is_pricing_issue(inspection.settlement_issue):
            raise PricingNotAvailable(inspection.settlement_issue)
        raise UsageVerificationFailed(inspection.settlement_issue)
    if (
        inspection.price is None
        or inspection.calculated_charge is None
        or inspection.calculated_input_cost is None
        or inspection.calculated_output_cost is None
    ):
        raise PricingNotAvailable(
            inspection.settlement_issue
            or "The historical price for this usage is not available."
        )


def _is_pricing_issue(issue: str) -> bool:
    lowered = issue.lower()
    return any(
        token in lowered
        for token in (
            "pricing version",
            "historical price",
            "price version",
            "currency",
            "price for this usage",
        )
    )


def _apply_settlement(
    request: ApiRequest,
    inspection: ReconciliationInspection,
    *,
    settlement_id: uuid.UUID | None,
) -> None:
    usage = inspection.usage
    price = inspection.price
    charge = inspection.calculated_charge
    assert usage is not None and price is not None and charge is not None

    if (
        request.developer_charge is not None
        and request.developer_charge != charge
    ):
        raise UsageVerificationFailed(
            "The request already records a different developer charge."
        )
    if (
        request.settlement_id is not None
        and settlement_id is not None
        and request.settlement_id != settlement_id
    ):
        raise UsageVerificationFailed(
            "The request already records a different settlement."
        )
    if request.currency is not None and request.currency != price.currency:
        raise UsageVerificationFailed(
            "The request currency does not match the historical price."
        )
    if (
        request.pricing_version is not None
        and request.pricing_version != price.version
    ):
        raise UsageVerificationFailed(
            "The request pricing version does not match the historical price."
        )

    if (
        usage.input_cost is None
        and usage.output_cost is None
        and usage.total_cost is None
    ):
        usage.input_cost = inspection.calculated_input_cost
        usage.output_cost = inspection.calculated_output_cost
        usage.total_cost = charge
    if usage.currency is None:
        usage.currency = price.currency
    if usage.pricing_version is None:
        usage.pricing_version = price.version

    request.billing_status = "settled"
    request.developer_charge = charge
    request.settlement_id = settlement_id
    request.currency = price.currency
    request.pricing_version = price.version
    # A trusted usage record was applied, so usage is now complete even if the
    # original streaming finalizer could not commit it.
    request.usage_complete = True


def _apply_release(request: ApiRequest) -> None:
    if request.developer_charge is not None:
        raise ReconciliationConflict(
            "The request carries a developer charge; release is not allowed."
        )
    if request.settlement_id is not None:
        raise ReconciliationConflict(
            "The request carries a settlement reference; release is not allowed."
        )
    request.billing_status = "released"


def _existing_settlement_result(
    inspection: ReconciliationInspection,
) -> ReconciliationResult:
    if inspection.release is not None and inspection.settlement is None:
        raise ReconciliationConflict(
            "The request is marked settled but only a release ledger exists."
        )
    if inspection.settlement is None:
        # A zero-token settlement can legitimately have no settlement row; the
        # unused reservation is released and the request is marked settled.
        if inspection.request.developer_charge != Decimal("0"):
            raise ReconciliationConflict(
                "The request is marked settled but no settlement ledger entry "
                "exists."
            )
        reference = inspection.release.id if inspection.release else None
    else:
        reference = inspection.settlement.id
    return ReconciliationResult(
        action="settle",
        billing_status="settled",
        idempotent=True,
        ledger_reference=reference,
        message="Request is already settled; no additional charge was made.",
    )


def _existing_release_result(
    inspection: ReconciliationInspection,
) -> ReconciliationResult:
    if inspection.settlement is not None:
        raise ReconciliationConflict(
            "The request is marked released but a settlement ledger exists."
        )
    if inspection.release is None:
        raise ReconciliationConflict(
            "The request is marked released but no release ledger entry exists."
        )
    return ReconciliationResult(
        action="release",
        billing_status="released",
        idempotent=True,
        ledger_reference=inspection.release.id,
        message="Request is already released; no additional release was made.",
    )


def _append_audit(
    request: ApiRequest,
    *,
    action: str,
    admin: UserContext | None,
    reason: str,
    evidence: str | None,
    note: str | None,
    previous_status: str | None,
    resulting_status: str | None,
    ledger_reference: uuid.UUID | None,
    usage_record_id: uuid.UUID | None,
) -> None:
    metadata = request.routing_metadata
    if metadata is None:
        metadata = {}
    if not isinstance(metadata, dict):
        raise ReconciliationConflict(
            "The request routing metadata is not a JSON object; refusing to "
            "overwrite it."
        )
    existing = metadata.get(AUDIT_KEY)
    if existing is None:
        existing = []
    if not isinstance(existing, list):
        raise ReconciliationConflict(
            "The reconciliation audit field is not a list; refusing to "
            "overwrite it."
        )

    entry: dict[str, Any] = {
        "gateway_request_id": request.request_id,
        "action": action,
        "admin_id": str(admin.user_id) if admin is not None else None,
        "admin_email": admin.email if admin is not None else None,
        "reason": reason,
        "evidence": evidence,
        "note": note,
        "previous_status": previous_status,
        "resulting_status": resulting_status,
        "ledger_reference": (
            str(ledger_reference) if ledger_reference is not None else None
        ),
        "usage_record_id": (
            str(usage_record_id) if usage_record_id is not None else None
        ),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }

    updated = dict(metadata)
    updated[AUDIT_KEY] = [*existing, entry]
    request.routing_metadata = updated


def _audit_entries(request: ApiRequest) -> list[dict[str, Any]]:
    metadata = request.routing_metadata
    if not isinstance(metadata, dict):
        return []
    entries = metadata.get(AUDIT_KEY)
    if not isinstance(entries, list):
        return []
    return [entry for entry in entries if isinstance(entry, dict)]


# ---------------------------------------------------------------------------
# Commit-failure recovery
# ---------------------------------------------------------------------------


def _recover_after_commit_failure(
    session: Session,
    *,
    action: str,
    gateway_request_id: str,
    tenant_id: uuid.UUID,
    admin: UserContext,
    reason: str,
) -> ReconciliationResult:
    """Inspect the ledger in a fresh session before deciding how to recover.

    Never release, settle or create ledger rows here. If the financial
    operation actually committed, report success. Otherwise preserve the
    reservation and record ``reconciliation_required`` so a retry can be made
    safely.
    """
    try:
        bind = session.get_bind()
        # A Session may be bound to a Connection; prefer its Engine so the
        # recovery transaction gets an independent connection.
        bind = getattr(bind, "engine", bind)
        fresh = Session(bind=bind, expire_on_commit=False)
    except Exception as exc:  # pragma: no cover - defensive
        logger.exception(
            "Could not open recovery session (gateway_request_id=%s)",
            gateway_request_id,
        )
        raise ReconciliationCommitFailed(
            "The final commit failed and the recovery session could not be "
            "opened; manual review is required."
        ) from exc

    try:
        request = fresh.scalar(
            select(ApiRequest)
            .where(ApiRequest.request_id == gateway_request_id)
            .order_by(ApiRequest.created_at.desc())
            .with_for_update()
        )
        if request is None:
            raise ReconciliationCommitFailed(
                "The final commit failed and the request row could not be "
                "found for recovery."
            )

        settlement = _ledger_entry(
            fresh, tenant_id, f"settle:{gateway_request_id}"
        )
        release = _ledger_entry(
            fresh, tenant_id, f"release:{gateway_request_id}"
        )

        if action == "settle":
            if request.billing_status == "settled" and (
                settlement is not None
                or (
                    release is not None
                    and request.developer_charge == Decimal("0")
                )
            ):
                return ReconciliationResult(
                    action="settle",
                    billing_status="settled",
                    idempotent=True,
                    ledger_reference=(
                        settlement.id if settlement is not None else release.id
                    ),
                    message=(
                        "The settlement committed despite the failed response; "
                        "no duplicate charge was made."
                    ),
                )
            ledger_note = (
                "Settlement ledger entry exists; request finalization must be "
                "retried."
                if settlement is not None
                else "No settlement ledger entry was committed."
            )
        else:
            if (
                request.billing_status == "released"
                and release is not None
                and settlement is None
            ):
                return ReconciliationResult(
                    action="release",
                    billing_status="released",
                    idempotent=True,
                    ledger_reference=release.id,
                    message=(
                        "The release committed despite the failed response; "
                        "no duplicate release was made."
                    ),
                )
            ledger_note = (
                "Release ledger entry exists; request finalization must be "
                "retried."
                if release is not None and settlement is None
                else "No release ledger entry was committed."
            )

        if request.billing_status not in ("settled", "released"):
            previous_status = request.billing_status
            request.billing_status = RECONCILIATION_STATUS
            _append_audit(
                request,
                action="recovery_after_commit_failure",
                admin=admin,
                reason=(
                    f"{reason} | Final commit failed; reservation preserved "
                    "for review."
                ),
                evidence=None,
                note=ledger_note,
                previous_status=previous_status,
                resulting_status=RECONCILIATION_STATUS,
                ledger_reference=(
                    settlement.id
                    if settlement is not None
                    else (release.id if release is not None else None)
                ),
                usage_record_id=None,
            )
            fresh.commit()

        raise ReconciliationCommitFailed(
            "The final commit failed. The reservation was preserved and the "
            "request remains reconciliation_required; retry the action after "
            "review. No duplicate financial operation was created."
        )
    except ReconciliationError:
        fresh.rollback()
        raise
    except SQLAlchemyError as exc:
        fresh.rollback()
        logger.exception(
            "Reconciliation recovery failed (gateway_request_id=%s)",
            gateway_request_id,
        )
        raise ReconciliationCommitFailed(
            "The final commit failed and recovery also failed; manual review "
            "is required. No funds were released or charged twice."
        ) from exc
    finally:
        fresh.close()


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------


def _require_confirmation(confirm: bool) -> None:
    if confirm is not True:
        raise ReconciliationConflict(
            "Explicit confirmation is required for a financial action."
        )


def _clean_text(value: str, *, field: str) -> str:
    cleaned = (value or "").strip()
    if len(cleaned) < 3:
        raise ReconciliationConflict(
            f"A mandatory {field} of at least 3 characters is required."
        )
    if len(cleaned) > 500:
        raise ReconciliationConflict(
            f"The {field} must be at most 500 characters."
        )
    return cleaned


def _clean_optional(value: str | None, *, field: str) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    if len(cleaned) > 1000:
        raise ReconciliationConflict(
            f"The {field} must be at most 1000 characters."
        )
    return cleaned
