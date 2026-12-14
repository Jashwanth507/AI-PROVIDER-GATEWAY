"""Administrative wallet reconciliation tests.

All providers are mocked or absent: these tests never call a provider and never
touch PostgreSQL/Supabase. The PostgreSQL row-locking tests remain separate and
opt-in.
"""

from __future__ import annotations

import threading
import uuid
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.auth.context import UserContext
from app.db.base import Base
from app.models import (
    ApiRequest,
    Transaction,
    TransactionType,
    UsageRecord,
    User,
    UserRole,
    Wallet,
)
from app.services import reconciliation as reconciliation_service
from app.services import wallet as wallet_service
from app.services.pricing import calculate_developer_charge, configure_model_price
from tests.auth_helpers import auth_header, login, register
from tests.factories import (
    create_api_key,
    create_model,
    create_provider,
    create_tenant,
    create_user,
    create_wallet,
)

INPUT_PER_MILLION = Decimal("10")
OUTPUT_PER_MILLION = Decimal("20")
INPUT_TOKENS = 100_000
OUTPUT_TOKENS = 50_000
EXPECTED_CHARGE = Decimal("2.000000")


def _admin_token(client: TestClient, db_session: Session) -> str:
    token = login_for(client, email="admin@example.com", tenant_name="Admin Tenant")
    user = db_session.scalar(select(User).where(User.email == "admin@example.com"))
    user.role = UserRole.SUPER_ADMIN
    db_session.commit()
    return token


def login_for(client: TestClient, *, email: str, tenant_name: str) -> str:
    assert register(client, email=email, tenant_name=tenant_name).status_code == 201
    return login(client, email=email)


def _tenant_admin_token(client: TestClient, *, email: str, tenant_name: str) -> str:
    return login_for(client, email=email, tenant_name=tenant_name)


class Seeded:
    def __init__(self, **kwargs) -> None:
        self.__dict__.update(kwargs)


def _seed(
    db_session: Session,
    *,
    request_id: str,
    with_usage: bool = True,
    status_code: int = 502,
    error_type: str | None = "SettlementRecordingFailed",
    upstream_request_id: str | None = None,
    stream_status: str | None = None,
    routing_metadata=None,
    usage_costs: bool = True,
    input_tokens: int = INPUT_TOKENS,
    output_tokens: int = OUTPUT_TOKENS,
    reservation_amount: Decimal = Decimal("60"),
    model_name: str = "recon-model",
) -> Seeded:
    tenant = create_tenant(db_session)
    user = create_user(db_session, tenant)
    api_key = create_api_key(db_session, tenant)
    provider = create_provider(db_session)
    model = create_model(db_session, provider, model_name=model_name)
    db_session.commit()
    price = configure_model_price(
        db_session,
        model_id=model.id,
        input_price_per_million=INPUT_PER_MILLION,
        output_price_per_million=OUTPUT_PER_MILLION,
    )
    wallet = create_wallet(db_session, tenant, balance=Decimal("100"))
    db_session.commit()

    reservation = wallet_service.reserve(
        db_session,
        tenant_id=tenant.id,
        amount=reservation_amount,
        gateway_request_id=request_id,
    )
    request = ApiRequest(
        tenant_id=tenant.id,
        api_key_id=api_key.id,
        user_id=user.id,
        request_id=request_id,
        upstream_request_id=upstream_request_id,
        requested_model=model_name,
        served_model=(
            None if status_code in (400, 404, 422, 429) else model_name
        ),
        model_name=model_name,
        provider_name=provider.provider_type,
        status_code=status_code,
        latency_ms=25,
        error_type=error_type,
        routing_metadata=(
            routing_metadata
            if routing_metadata is not None
            else {"strategy": "priority", "attempts": [{"provider": "mock"}]}
        ),
        stream_status=stream_status,
        billing_status="reconciliation_required",
        reservation_id=reservation.id,
        currency=price.currency,
        pricing_version=price.version,
    )
    db_session.add(request)
    db_session.commit()

    usage = None
    if with_usage:
        input_cost, output_cost, total_cost = calculate_developer_charge(
            price, input_tokens=input_tokens, output_tokens=output_tokens
        )
        usage = UsageRecord(
            tenant_id=tenant.id,
            api_key_id=api_key.id,
            provider_id=provider.id,
            model_id=model.id,
            provider_name=provider.provider_type,
            model_name=model_name,
            request_id=request_id,
            upstream_request_id=upstream_request_id,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=input_tokens + output_tokens,
            input_cost=input_cost if usage_costs else None,
            output_cost=output_cost if usage_costs else None,
            total_cost=total_cost if usage_costs else None,
            currency=price.currency,
            pricing_version=price.version,
        )
        db_session.add(usage)
        db_session.commit()

    return Seeded(
        tenant=tenant,
        user=user,
        api_key=api_key,
        provider=provider,
        model=model,
        price=price,
        wallet=wallet,
        reservation=reservation,
        request=request,
        usage=usage,
        request_id=request_id,
    )


def _settle_payload(usage_id: uuid.UUID, **overrides):
    payload = {
        "reason": "Provider usage verified against the billing export",
        "expected_usage_record_id": str(usage_id),
        "confirm": True,
    }
    payload.update(overrides)
    return payload


def _release_payload(**overrides):
    payload = {
        "reason": "Provider confirmed the request was rejected before billing",
        "evidence": "provider-log:req-123 rejected with 400, no usage",
        "confirm": True,
    }
    payload.update(overrides)
    return payload


def _post_settle(
    client: TestClient, token: str, request_id: str, usage_id: uuid.UUID, **overrides
):
    return client.post(
        f"/admin/billing/reconciliation/{request_id}/settle",
        json=_settle_payload(usage_id, **overrides),
        headers=auth_header(token),
    )


def _post_release(
    client: TestClient, token: str, request_id: str, **overrides
):
    return client.post(
        f"/admin/billing/reconciliation/{request_id}/release",
        json=_release_payload(**overrides),
        headers=auth_header(token),
    )


def _wallet(db_session: Session, tenant_id) -> Wallet:
    wallet = db_session.scalar(
        select(Wallet).where(Wallet.tenant_id == tenant_id)
    )
    db_session.refresh(wallet)
    return wallet


def _transaction_count(
    db_session: Session, request_id: str, transaction_type: TransactionType
) -> int:
    return db_session.scalar(
        select(func.count())
        .select_from(Transaction)
        .where(
            Transaction.reference_id == request_id,
            Transaction.transaction_type == transaction_type,
        )
    )


def _audit_entries(db_session: Session, request_id: str) -> list[dict]:
    row = db_session.scalar(
        select(ApiRequest).where(ApiRequest.request_id == request_id)
    )
    db_session.refresh(row)
    metadata = row.routing_metadata or {}
    return metadata.get("reconciliation_actions", [])


# ---------------------------------------------------------------------------
# Success paths and audit
# ---------------------------------------------------------------------------


def test_admin_settles_with_verified_usage_and_audit(
    client: TestClient, db_session: Session
) -> None:
    request_id = "gw-recon-settle"
    seeded = _seed(db_session, request_id=request_id, usage_costs=False)
    admin = _admin_token(client, db_session)

    response = _post_settle(
        client, admin, request_id, seeded.usage.id, note="Reviewed export 42"
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["billing_status"] == "settled"
    assert body["idempotent"] is False
    assert body["ledger_reference"] is not None

    db_session.expire_all()
    wallet = _wallet(db_session, seeded.tenant.id)
    assert wallet.balance == Decimal("98")
    assert wallet.reserved_balance == Decimal("0")

    row = db_session.scalar(
        select(ApiRequest).where(ApiRequest.request_id == request_id)
    )
    assert row.billing_status == "settled"
    assert row.developer_charge == EXPECTED_CHARGE
    assert row.settlement_id == uuid.UUID(body["ledger_reference"])
    assert row.usage_complete is True

    usage = db_session.scalar(
        select(UsageRecord).where(UsageRecord.request_id == request_id)
    )
    assert usage.total_cost == EXPECTED_CHARGE
    assert usage.input_cost == Decimal("1.000000")
    assert usage.output_cost == Decimal("1.000000")

    assert _transaction_count(
        db_session, request_id, TransactionType.SETTLEMENT
    ) == 1
    assert _transaction_count(
        db_session, request_id, TransactionType.RELEASE
    ) == 1

    audit = _audit_entries(db_session, request_id)
    assert [entry["action"] for entry in audit] == ["settle"]
    assert audit[0]["gateway_request_id"] == request_id
    assert audit[0]["admin_email"] == "admin@example.com"
    assert audit[0]["reason"] == "Provider usage verified against the billing export"
    assert audit[0]["previous_status"] == "reconciliation_required"
    assert audit[0]["resulting_status"] == "settled"
    assert audit[0]["ledger_reference"] == body["ledger_reference"]
    assert audit[0]["note"] == "Reviewed export 42"

    # Existing routing metadata is preserved, not overwritten.
    assert row.routing_metadata["strategy"] == "priority"
    assert row.routing_metadata["attempts"] == [{"provider": "mock"}]


def test_admin_releases_confirmed_non_billable_request(
    client: TestClient, db_session: Session
) -> None:
    request_id = "gw-recon-release"
    seeded = _seed(
        db_session,
        request_id=request_id,
        with_usage=False,
        status_code=400,
        error_type="ProviderInvalidRequest",
    )
    admin = _admin_token(client, db_session)

    response = _post_release(client, admin, request_id)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["billing_status"] == "released"
    assert body["idempotent"] is False

    db_session.expire_all()
    wallet = _wallet(db_session, seeded.tenant.id)
    assert wallet.balance == Decimal("100")
    assert wallet.reserved_balance == Decimal("0")

    row = db_session.scalar(
        select(ApiRequest).where(ApiRequest.request_id == request_id)
    )
    assert row.billing_status == "released"
    assert row.developer_charge is None

    assert _transaction_count(
        db_session, request_id, TransactionType.RELEASE
    ) == 1
    assert _transaction_count(
        db_session, request_id, TransactionType.SETTLEMENT
    ) == 0

    audit = _audit_entries(db_session, request_id)
    assert audit[0]["action"] == "release"
    assert audit[0]["evidence"].startswith("provider-log:")
    assert audit[0]["resulting_status"] == "released"


# ---------------------------------------------------------------------------
# Blocked settlement
# ---------------------------------------------------------------------------


def test_missing_usage_blocks_settlement(
    client: TestClient, db_session: Session
) -> None:
    request_id = "gw-recon-no-usage"
    seeded = _seed(db_session, request_id=request_id, with_usage=False)
    admin = _admin_token(client, db_session)

    response = _post_settle(client, admin, request_id, uuid.uuid4())

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "usage_not_available"

    db_session.expire_all()
    wallet = _wallet(db_session, seeded.tenant.id)
    assert wallet.balance == Decimal("100")
    assert wallet.reserved_balance == Decimal("60")
    assert _transaction_count(
        db_session, request_id, TransactionType.SETTLEMENT
    ) == 0
    row = db_session.scalar(
        select(ApiRequest).where(ApiRequest.request_id == request_id)
    )
    assert row.billing_status == "reconciliation_required"


def test_settlement_rejects_wrong_expected_usage_record(
    client: TestClient, db_session: Session
) -> None:
    request_id = "gw-recon-wrong-usage"
    seeded = _seed(db_session, request_id=request_id)
    admin = _admin_token(client, db_session)

    response = _post_settle(client, admin, request_id, uuid.uuid4())

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "usage_verification_failed"
    db_session.expire_all()
    assert _wallet(db_session, seeded.tenant.id).reserved_balance == Decimal("60")


def test_charge_above_reservation_is_rejected(
    client: TestClient, db_session: Session
) -> None:
    request_id = "gw-recon-overage"
    seeded = _seed(
        db_session,
        request_id=request_id,
        reservation_amount=Decimal("1.50"),
        input_tokens=100_000,
        output_tokens=50_000,
    )
    admin = _admin_token(client, db_session)

    response = _post_settle(client, admin, request_id, seeded.usage.id)

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "charge_exceeds_reservation"
    db_session.expire_all()
    wallet = _wallet(db_session, seeded.tenant.id)
    assert wallet.balance == Decimal("100")
    assert wallet.reserved_balance == Decimal("1.5")


def test_missing_price_version_blocks_settlement(
    client: TestClient, db_session: Session
) -> None:
    request_id = "gw-recon-no-price"
    seeded = _seed(db_session, request_id=request_id)
    seeded.usage.pricing_version = None
    db_session.commit()
    admin = _admin_token(client, db_session)

    response = _post_settle(client, admin, request_id, seeded.usage.id)

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "pricing_not_available"


def test_usage_identity_mismatch_blocks_settlement(
    client: TestClient, db_session: Session
) -> None:
    request_id = "gw-recon-identity"
    seeded = _seed(db_session, request_id=request_id)
    seeded.usage.api_key_id = seeded.request.api_key_id
    seeded.usage.model_name = "different-model"
    db_session.commit()
    admin = _admin_token(client, db_session)

    response = _post_settle(client, admin, request_id, seeded.usage.id)

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "usage_verification_failed"


# ---------------------------------------------------------------------------
# Blocked release
# ---------------------------------------------------------------------------


def test_ambiguous_timeout_blocks_release(
    client: TestClient, db_session: Session
) -> None:
    request_id = "gw-recon-timeout"
    seeded = _seed(
        db_session,
        request_id=request_id,
        with_usage=False,
        status_code=504,
        error_type="ProviderTimeoutError",
    )
    admin = _admin_token(client, db_session)

    response = _post_release(client, admin, request_id)

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "release_evidence_insufficient"
    db_session.expire_all()
    wallet = _wallet(db_session, seeded.tenant.id)
    assert wallet.balance == Decimal("100")
    assert wallet.reserved_balance == Decimal("60")
    assert _transaction_count(
        db_session, request_id, TransactionType.RELEASE
    ) == 0


def test_interrupted_stream_blocks_release(
    client: TestClient, db_session: Session
) -> None:
    request_id = "gw-recon-interrupted"
    seeded = _seed(
        db_session,
        request_id=request_id,
        with_usage=False,
        status_code=200,
        error_type=None,
        stream_status="interrupted",
    )
    admin = _admin_token(client, db_session)

    response = _post_release(client, admin, request_id)

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "release_evidence_insufficient"
    assert _wallet(db_session, seeded.tenant.id).reserved_balance == Decimal("60")


def test_usage_present_blocks_release(
    client: TestClient, db_session: Session
) -> None:
    request_id = "gw-recon-release-usage"
    seeded = _seed(db_session, request_id=request_id, with_usage=True)
    admin = _admin_token(client, db_session)

    response = _post_release(client, admin, request_id)

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "release_evidence_insufficient"
    assert _wallet(db_session, seeded.tenant.id).reserved_balance == Decimal("60")


# ---------------------------------------------------------------------------
# Validation, authentication and tenant isolation
# ---------------------------------------------------------------------------


def test_missing_reason_is_rejected(
    client: TestClient, db_session: Session
) -> None:
    request_id = "gw-recon-no-reason"
    seeded = _seed(db_session, request_id=request_id)
    admin = _admin_token(client, db_session)

    response = client.post(
        f"/admin/billing/reconciliation/{request_id}/settle",
        json={
            "expected_usage_record_id": str(seeded.usage.id),
            "confirm": True,
        },
        headers=auth_header(admin),
    )
    assert response.status_code == 422

    release = client.post(
        f"/admin/billing/reconciliation/{request_id}/release",
        json={"evidence": "provider-log:rejected", "confirm": True},
        headers=auth_header(admin),
    )
    assert release.status_code == 422

    missing_evidence = client.post(
        f"/admin/billing/reconciliation/{request_id}/release",
        json={
            "reason": "Provider confirmed rejection",
            "confirm": True,
        },
        headers=auth_header(admin),
    )
    assert missing_evidence.status_code == 422
    assert "evidence" in missing_evidence.text


def test_explicit_confirmation_is_required(
    client: TestClient, db_session: Session
) -> None:
    request_id = "gw-recon-no-confirm"
    seeded = _seed(db_session, request_id=request_id)
    admin = _admin_token(client, db_session)

    response = _post_settle(
        client, admin, request_id, seeded.usage.id, confirm=False
    )
    assert response.status_code == 422
    assert "confirmation" in response.text

    omitted = client.post(
        f"/admin/billing/reconciliation/{request_id}/settle",
        json={
            "reason": "Provider usage verified against the billing export",
            "expected_usage_record_id": str(seeded.usage.id),
        },
        headers=auth_header(admin),
    )
    assert omitted.status_code == 422
    assert "confirm" in omitted.text


def test_settlement_rejects_admin_supplied_token_counts(
    client: TestClient, db_session: Session
) -> None:
    request_id = "gw-recon-token-injection"
    seeded = _seed(db_session, request_id=request_id)
    admin = _admin_token(client, db_session)

    payload = _settle_payload(seeded.usage.id)
    payload["input_tokens"] = 1
    payload["output_tokens"] = 1
    response = client.post(
        f"/admin/billing/reconciliation/{request_id}/settle",
        json=payload,
        headers=auth_header(admin),
    )

    assert response.status_code == 422
    assert "input_tokens" in response.text
    db_session.expire_all()
    wallet = _wallet(db_session, seeded.tenant.id)
    assert wallet.balance == Decimal("100")
    assert wallet.reserved_balance == Decimal("60")
    assert _transaction_count(
        db_session, request_id, TransactionType.SETTLEMENT
    ) == 0


def test_non_admin_cannot_execute_reconciliation(
    client: TestClient, db_session: Session
) -> None:
    request_id = "gw-recon-non-admin"
    seeded = _seed(db_session, request_id=request_id)
    _admin_token(client, db_session)
    tenant_admin = _tenant_admin_token(
        client, email="tenant-admin@example.com", tenant_name="Tenant Admin"
    )
    developer = _tenant_admin_token(
        client, email="developer@example.com", tenant_name="Developer Tenant"
    )

    for token in (tenant_admin, developer):
        response = _post_settle(client, token, request_id, seeded.usage.id)
        assert response.status_code == 403

    unauth = client.get(f"/admin/billing/reconciliation/{request_id}")
    assert unauth.status_code == 401

    # API-key authentication is not super-admin authentication.
    api_response = client.get(
        f"/admin/billing/reconciliation/{request_id}",
        headers={"Authorization": "Bearer aig_live_deadbeef_secret"},
    )
    assert api_response.status_code == 401


def test_wrong_tenant_admin_cannot_access_other_tenant_request(
    client: TestClient, db_session: Session
) -> None:
    request_id = "gw-recon-tenant-a"
    _seed(db_session, request_id=request_id)
    _admin_token(client, db_session)
    tenant_b_admin = _tenant_admin_token(
        client, email="admin-b@example.com", tenant_name="Tenant B"
    )

    detail = client.get(
        f"/admin/billing/reconciliation/{request_id}",
        headers=auth_header(tenant_b_admin),
    )
    assert detail.status_code == 403

    settle = client.post(
        f"/admin/billing/reconciliation/{request_id}/release",
        json=_release_payload(),
        headers=auth_header(tenant_b_admin),
    )
    assert settle.status_code == 403


# ---------------------------------------------------------------------------
# Idempotency and conflicting states
# ---------------------------------------------------------------------------


def test_duplicate_settlement_does_not_charge_twice(
    client: TestClient, db_session: Session
) -> None:
    request_id = "gw-recon-duplicate-settle"
    seeded = _seed(db_session, request_id=request_id)
    admin = _admin_token(client, db_session)

    first = _post_settle(client, admin, request_id, seeded.usage.id)
    second = _post_settle(client, admin, request_id, seeded.usage.id)

    assert first.status_code == 200
    assert second.status_code == 200
    assert second.json()["idempotent"] is True
    assert second.json()["ledger_reference"] == first.json()["ledger_reference"]

    db_session.expire_all()
    wallet = _wallet(db_session, seeded.tenant.id)
    assert wallet.balance == Decimal("98")
    assert wallet.reserved_balance == Decimal("0")
    assert _transaction_count(
        db_session, request_id, TransactionType.SETTLEMENT
    ) == 1


def test_duplicate_release_does_not_release_twice(
    client: TestClient, db_session: Session
) -> None:
    request_id = "gw-recon-duplicate-release"
    seeded = _seed(
        db_session,
        request_id=request_id,
        with_usage=False,
        status_code=400,
        error_type="ProviderInvalidRequest",
    )
    admin = _admin_token(client, db_session)

    first = _post_release(client, admin, request_id)
    second = _post_release(client, admin, request_id)

    assert first.status_code == 200
    assert second.status_code == 200
    assert second.json()["idempotent"] is True
    assert second.json()["ledger_reference"] == first.json()["ledger_reference"]

    db_session.expire_all()
    assert _wallet(db_session, seeded.tenant.id).reserved_balance == Decimal("0")
    assert _transaction_count(
        db_session, request_id, TransactionType.RELEASE
    ) == 1


def test_settlement_after_release_is_rejected(
    client: TestClient, db_session: Session
) -> None:
    request_id = "gw-recon-settle-after-release"
    seeded = _seed(
        db_session,
        request_id=request_id,
        with_usage=False,
        status_code=400,
        error_type="ProviderInvalidRequest",
    )
    admin = _admin_token(client, db_session)
    assert _post_release(client, admin, request_id).status_code == 200

    # Even if a usage record later appears, a released request cannot be settled.
    seeded.request.billing_status = "released"
    db_session.commit()
    usage_id = uuid.uuid4()

    response = _post_settle(client, admin, request_id, usage_id)

    assert response.status_code == 409
    assert "released" in response.text.lower()
    db_session.expire_all()
    assert _transaction_count(
        db_session, request_id, TransactionType.SETTLEMENT
    ) == 0


def test_release_after_settlement_is_rejected(
    client: TestClient, db_session: Session
) -> None:
    request_id = "gw-recon-release-after-settle"
    seeded = _seed(db_session, request_id=request_id)
    admin = _admin_token(client, db_session)
    assert _post_settle(client, admin, request_id, seeded.usage.id).status_code == 200

    response = _post_release(client, admin, request_id)

    assert response.status_code == 409
    assert "settled" in response.text.lower()
    db_session.expire_all()
    wallet = _wallet(db_session, seeded.tenant.id)
    assert wallet.balance == Decimal("98")
    assert wallet.reserved_balance == Decimal("0")
    assert _transaction_count(
        db_session, request_id, TransactionType.RELEASE
    ) == 1  # the unused-remainder release from the original settlement


def test_committed_settlement_without_request_update_is_finalized(
    client: TestClient, db_session: Session
) -> None:
    request_id = "gw-recon-ledger-recovery"
    seeded = _seed(db_session, request_id=request_id)
    admin = _admin_token(client, db_session)

    # Simulate an ambiguous commit: the settlement ledger committed but the
    # request row was left reconciliation_required.
    wallet_service.settle(
        db_session,
        tenant_id=seeded.tenant.id,
        gateway_request_id=request_id,
        charge=EXPECTED_CHARGE,
        pricing_version=seeded.price.version,
        commit=True,
    )
    db_session.expire_all()
    row = db_session.scalar(
        select(ApiRequest).where(ApiRequest.request_id == request_id)
    )
    row.billing_status = "reconciliation_required"
    db_session.commit()
    settlement_before = _transaction_count(
        db_session, request_id, TransactionType.SETTLEMENT
    )

    response = _post_settle(client, admin, request_id, seeded.usage.id)

    assert response.status_code == 200, response.text
    assert response.json()["idempotent"] is True
    db_session.expire_all()
    row = db_session.scalar(
        select(ApiRequest).where(ApiRequest.request_id == request_id)
    )
    assert row.billing_status == "settled"
    assert _transaction_count(
        db_session, request_id, TransactionType.SETTLEMENT
    ) == settlement_before == 1


# ---------------------------------------------------------------------------
# Rollback and fresh-session recovery
# ---------------------------------------------------------------------------


def test_committed_zero_charge_settlement_is_finalized_without_new_ledger(
    client: TestClient, db_session: Session
) -> None:
    request_id = "gw-recon-zero-charge"
    seeded = _seed(
        db_session,
        request_id=request_id,
        input_tokens=0,
        output_tokens=0,
    )
    admin = _admin_token(client, db_session)

    # A zero-charge settlement creates no settlement row, only a full release.
    wallet_service.settle(
        db_session,
        tenant_id=seeded.tenant.id,
        gateway_request_id=request_id,
        charge=Decimal("0"),
        pricing_version=seeded.price.version,
        commit=True,
    )
    db_session.expire_all()
    release_before = db_session.scalar(
        select(Transaction).where(
            Transaction.reference_id == request_id,
            Transaction.transaction_type == TransactionType.RELEASE,
        )
    )
    assert release_before is not None

    response = _post_settle(client, admin, request_id, seeded.usage.id)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["billing_status"] == "settled"
    assert body["idempotent"] is True
    assert body["ledger_reference"] == str(release_before.id)

    db_session.expire_all()
    row = db_session.scalar(
        select(ApiRequest).where(ApiRequest.request_id == request_id)
    )
    assert row.billing_status == "settled"
    assert row.developer_charge == Decimal("0")
    assert row.settlement_id is None
    wallet = _wallet(db_session, seeded.tenant.id)
    assert wallet.balance == Decimal("100")
    assert wallet.reserved_balance == Decimal("0")
    assert _transaction_count(
        db_session, request_id, TransactionType.SETTLEMENT
    ) == 0
    assert _transaction_count(
        db_session, request_id, TransactionType.RELEASE
    ) == 1
    audit = _audit_entries(db_session, request_id)
    assert audit[0]["action"] == "settle"
    assert audit[0]["ledger_reference"] == str(release_before.id)


def test_commit_failure_rolls_back_settlement_and_marks_reconciliation(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    request_id = "gw-recon-commit-fail"
    seeded = _seed(db_session, request_id=request_id, usage_costs=False)
    admin = _admin_token(client, db_session)

    original_commit = db_session.commit
    state = {"failed": False}

    def failing_commit():
        if not state["failed"]:
            state["failed"] = True
            raise SQLAlchemyError("simulated final commit failure")
        return original_commit()

    monkeypatch.setattr(db_session, "commit", failing_commit)

    response = _post_settle(client, admin, request_id, seeded.usage.id)

    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "reconciliation_commit_failed"

    db_session.rollback()
    db_session.expire_all()
    wallet = _wallet(db_session, seeded.tenant.id)
    assert wallet.balance == Decimal("100")
    assert wallet.reserved_balance == Decimal("60")
    assert _transaction_count(
        db_session, request_id, TransactionType.SETTLEMENT
    ) == 0

    row = db_session.scalar(
        select(ApiRequest).where(ApiRequest.request_id == request_id)
    )
    assert row.billing_status == "reconciliation_required"
    assert row.developer_charge is None

    usage = db_session.scalar(
        select(UsageRecord).where(UsageRecord.request_id == request_id)
    )
    assert usage.total_cost is None

    audit = _audit_entries(db_session, request_id)
    assert [entry["action"] for entry in audit] == [
        "recovery_after_commit_failure"
    ]
    assert audit[0]["admin_email"] == "admin@example.com"


def test_commit_failure_rolls_back_release_and_marks_reconciliation(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    request_id = "gw-recon-release-fail"
    seeded = _seed(
        db_session,
        request_id=request_id,
        with_usage=False,
        status_code=400,
        error_type="ProviderInvalidRequest",
    )
    admin = _admin_token(client, db_session)

    original_commit = db_session.commit
    state = {"failed": False}

    def failing_commit():
        if not state["failed"]:
            state["failed"] = True
            raise SQLAlchemyError("simulated final commit failure")
        return original_commit()

    monkeypatch.setattr(db_session, "commit", failing_commit)

    response = _post_release(client, admin, request_id)

    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "reconciliation_commit_failed"

    db_session.rollback()
    db_session.expire_all()
    wallet = _wallet(db_session, seeded.tenant.id)
    assert wallet.balance == Decimal("100")
    assert wallet.reserved_balance == Decimal("60")
    assert _transaction_count(
        db_session, request_id, TransactionType.RELEASE
    ) == 0

    row = db_session.scalar(
        select(ApiRequest).where(ApiRequest.request_id == request_id)
    )
    assert row.billing_status == "reconciliation_required"
    audit = _audit_entries(db_session, request_id)
    assert [entry["action"] for entry in audit] == [
        "recovery_after_commit_failure"
    ]


# ---------------------------------------------------------------------------
# Keep pending
# ---------------------------------------------------------------------------


def test_keep_pending_requires_a_reason(
    client: TestClient, db_session: Session
) -> None:
    request_id = "gw-recon-keep-no-reason"
    seeded = _seed(db_session, request_id=request_id, with_usage=False)
    admin = _admin_token(client, db_session)

    response = client.post(
        f"/admin/billing/reconciliation/{request_id}/keep-pending",
        json={"note": "No reason supplied"},
        headers=auth_header(admin),
    )

    assert response.status_code == 422
    assert "reason" in response.text
    db_session.expire_all()
    assert _wallet(db_session, seeded.tenant.id).reserved_balance == Decimal("60")


def test_keep_pending_is_rejected_after_settlement(
    client: TestClient, db_session: Session
) -> None:
    request_id = "gw-recon-keep-after-settle"
    seeded = _seed(db_session, request_id=request_id)
    admin = _admin_token(client, db_session)
    assert _post_settle(client, admin, request_id, seeded.usage.id).status_code == 200

    response = client.post(
        f"/admin/billing/reconciliation/{request_id}/keep-pending",
        json={"reason": "Trying to keep a settled request pending"},
        headers=auth_header(admin),
    )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "not_reconcilable"
    db_session.expire_all()
    wallet = _wallet(db_session, seeded.tenant.id)
    assert wallet.balance == Decimal("98")
    assert wallet.reserved_balance == Decimal("0")


def test_keep_pending_preserves_reservation_and_status(
    client: TestClient, db_session: Session
) -> None:
    request_id = "gw-recon-keep-pending"
    seeded = _seed(db_session, request_id=request_id, with_usage=False)
    admin = _admin_token(client, db_session)

    response = client.post(
        f"/admin/billing/reconciliation/{request_id}/keep-pending",
        json={
            "reason": "Provider support ticket is still open",
            "note": "Awaiting provider billing export",
        },
        headers=auth_header(admin),
    )

    assert response.status_code == 200, response.text
    assert response.json()["billing_status"] == "reconciliation_required"

    db_session.expire_all()
    wallet = _wallet(db_session, seeded.tenant.id)
    assert wallet.balance == Decimal("100")
    assert wallet.reserved_balance == Decimal("60")
    row = db_session.scalar(
        select(ApiRequest).where(ApiRequest.request_id == request_id)
    )
    assert row.billing_status == "reconciliation_required"
    assert _transaction_count(
        db_session, request_id, TransactionType.SETTLEMENT
    ) == 0
    assert _transaction_count(
        db_session, request_id, TransactionType.RELEASE
    ) == 0
    audit = _audit_entries(db_session, request_id)
    assert audit[0]["action"] == "keep_pending"
    assert audit[0]["note"] == "Awaiting provider billing export"


# ---------------------------------------------------------------------------
# Inspection and pagination
# ---------------------------------------------------------------------------


def test_inspection_returns_only_safe_fields(
    client: TestClient, db_session: Session
) -> None:
    request_id = "gw-recon-inspect"
    seeded = _seed(db_session, request_id=request_id)
    admin = _admin_token(client, db_session)

    response = client.get(
        f"/admin/billing/reconciliation/{request_id}",
        headers=auth_header(admin),
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["request_id"] == request_id
    assert body["tenant_id"] == str(seeded.tenant.id)
    assert body["billing_status"] == "reconciliation_required"
    assert body["reservation_amount"] == "60"
    assert body["reservation_outstanding"] is True
    assert body["usage"]["id"] == str(seeded.usage.id)
    assert body["calculated_charge"] == "2"
    assert body["settlement_allowed"] is True
    assert body["release_allowed"] is False
    assert body["settlement_blocker"] is None
    assert body["release_blocker"] is not None
    assert body["audit_entries"] == []
    serialized = response.text.lower()
    assert "api_key" not in serialized
    assert "authorization" not in serialized
    assert "secret" not in serialized
    assert "password" not in serialized


def test_reconciliation_listing_supports_offset(
    client: TestClient, db_session: Session
) -> None:
    _seed(db_session, request_id="gw-list-1", with_usage=False)
    _seed(db_session, request_id="gw-list-2", with_usage=False)
    admin = _admin_token(client, db_session)

    first = client.get(
        "/admin/billing/reconciliation?limit=1&offset=0",
        headers=auth_header(admin),
    )
    second = client.get(
        "/admin/billing/reconciliation?limit=1&offset=1",
        headers=auth_header(admin),
    )

    assert first.status_code == 200
    assert second.status_code == 200
    assert len(first.json()) == 1
    assert len(second.json()) == 1
    assert first.json()[0]["request_id"] != second.json()[0]["request_id"]


# ---------------------------------------------------------------------------
# Service-level concurrent duplicates (SQLite idempotency, not PG locking)
# ---------------------------------------------------------------------------


def test_concurrent_duplicate_settlements_create_one_charge(tmp_path) -> None:
    engine = create_engine(
        f"sqlite+pysqlite:///{tmp_path / 'reconciliation.db'}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    request_id = "gw-recon-concurrent-settle"

    with factory() as setup:
        seeded = _seed(setup, request_id=request_id)
        admin_id = seeded.user.id
        tenant_id = seeded.tenant.id
        usage_id = seeded.usage.id

    admin = UserContext(
        user_id=admin_id,
        tenant_id=tenant_id,
        role="super_admin",
        email="admin@example.com",
    )
    barrier = threading.Barrier(2)
    results = []
    errors = []

    def worker() -> None:
        with factory() as session:
            try:
                barrier.wait(timeout=10)
                result = reconciliation_service.settle_request(
                    session,
                    gateway_request_id=request_id,
                    admin=admin,
                    reason="Concurrent duplicate settlement test",
                    expected_usage_record_id=usage_id,
                    confirm=True,
                )
                results.append(result)
            except Exception as exc:  # recorded and asserted below
                errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert all(not thread.is_alive() for thread in threads)

    # SQLite cannot prove PostgreSQL row locking. It does prove the ledger
    # idempotency backstop: a loser may receive a 503 recovery response, but
    # there must never be two settlement ledger rows or a double charge.
    assert all(
        isinstance(error, reconciliation_service.ReconciliationCommitFailed)
        for error in errors
    ), errors

    with factory() as verify:
        wallet = verify.scalar(
            select(Wallet).where(Wallet.tenant_id == tenant_id)
        )
        assert wallet.balance == Decimal("98")
        assert wallet.reserved_balance == Decimal("0")
        settlement_count = verify.scalar(
            select(func.count())
            .select_from(Transaction)
            .where(
                Transaction.reference_id == request_id,
                Transaction.transaction_type == TransactionType.SETTLEMENT,
            )
        )
        assert settlement_count == 1

        row = verify.scalar(
            select(ApiRequest).where(ApiRequest.request_id == request_id)
        )
        if row.billing_status != "settled":
            # A losing 503 leaves reconciliation_required but the ledger is
            # already charged. A retry must finalize without a second charge.
            reconciliation_service.settle_request(
                verify,
                gateway_request_id=request_id,
                admin=admin,
                reason="Retry after concurrent recovery",
                expected_usage_record_id=usage_id,
                confirm=True,
            )
            verify.expire_all()
            row = verify.scalar(
                select(ApiRequest).where(ApiRequest.request_id == request_id)
            )
        assert row.billing_status == "settled"
        assert verify.scalar(
            select(func.count())
            .select_from(Transaction)
            .where(
                Transaction.reference_id == request_id,
                Transaction.transaction_type == TransactionType.SETTLEMENT,
            )
        ) == 1
        assert verify.scalar(
            select(Wallet.balance).where(Wallet.tenant_id == tenant_id)
        ) == Decimal("98")

    engine.dispose()


def test_concurrent_duplicate_releases_release_once(tmp_path) -> None:
    engine = create_engine(
        f"sqlite+pysqlite:///{tmp_path / 'reconciliation-release.db'}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    request_id = "gw-recon-concurrent-release"

    with factory() as setup:
        seeded = _seed(
            setup,
            request_id=request_id,
            with_usage=False,
            status_code=400,
            error_type="ProviderInvalidRequest",
        )
        admin_id = seeded.user.id
        tenant_id = seeded.tenant.id

    admin = UserContext(
        user_id=admin_id,
        tenant_id=tenant_id,
        role="super_admin",
        email="admin@example.com",
    )
    barrier = threading.Barrier(2)
    errors = []

    def worker() -> None:
        with factory() as session:
            try:
                barrier.wait(timeout=10)
                reconciliation_service.release_request(
                    session,
                    gateway_request_id=request_id,
                    admin=admin,
                    reason="Concurrent duplicate release test",
                    evidence="provider-log: confirmed rejection",
                    confirm=True,
                )
            except Exception as exc:  # recorded and asserted below
                errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert all(not thread.is_alive() for thread in threads)
    assert all(
        isinstance(error, reconciliation_service.ReconciliationCommitFailed)
        for error in errors
    ), errors

    with factory() as verify:
        wallet = verify.scalar(
            select(Wallet).where(Wallet.tenant_id == tenant_id)
        )
        assert wallet.balance == Decimal("100")
        assert wallet.reserved_balance == Decimal("0")
        assert verify.scalar(
            select(func.count())
            .select_from(Transaction)
            .where(
                Transaction.reference_id == request_id,
                Transaction.transaction_type == TransactionType.RELEASE,
            )
        ) == 1

        row = verify.scalar(
            select(ApiRequest).where(ApiRequest.request_id == request_id)
        )
        if row.billing_status != "released":
            reconciliation_service.release_request(
                verify,
                gateway_request_id=request_id,
                admin=admin,
                reason="Retry after concurrent release recovery",
                evidence="provider-log: confirmed rejection",
                confirm=True,
            )
            verify.expire_all()
            row = verify.scalar(
                select(ApiRequest).where(ApiRequest.request_id == request_id)
            )
        assert row.billing_status == "released"
        assert verify.scalar(
            select(func.count())
            .select_from(Transaction)
            .where(
                Transaction.reference_id == request_id,
                Transaction.transaction_type == TransactionType.RELEASE,
            )
        ) == 1

    engine.dispose()
