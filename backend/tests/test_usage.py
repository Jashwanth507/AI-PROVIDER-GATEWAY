from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import ApiRequest, ApiKey, Model, Tenant, UsageRecord
from tests.factories import (
    create_api_key,
    create_api_request,
    create_model,
    create_provider,
    create_tenant,
    create_usage_record,
)


def _create_graph(
    db_session: Session,
) -> tuple[Tenant, ApiKey, Model]:
    tenant = create_tenant(db_session)
    api_key = create_api_key(db_session, tenant)
    provider = create_provider(db_session)
    model = create_model(db_session, provider)
    return tenant, api_key, model


def test_usage_record_creation(db_session: Session) -> None:
    tenant, api_key, model = _create_graph(db_session)
    record = create_usage_record(db_session, tenant, api_key, model)
    db_session.commit()

    assert record.tenant.id == tenant.id
    assert record.api_key.id == api_key.id
    assert record.model.id == model.id
    assert record.provider.id == model.provider_id
    assert record.total_tokens == 15
    assert record.total_cost == Decimal("0.30")


def test_usage_record_rejects_mismatched_total_tokens(
    db_session: Session,
) -> None:
    tenant, api_key, model = _create_graph(db_session)

    with pytest.raises(IntegrityError):
        create_usage_record(
            db_session,
            tenant,
            api_key,
            model,
            input_tokens=10,
            output_tokens=5,
            total_tokens=99,
        )

    db_session.rollback()


def test_usage_record_rejects_negative_tokens(db_session: Session) -> None:
    tenant, api_key, model = _create_graph(db_session)

    with pytest.raises(IntegrityError):
        create_usage_record(
            db_session,
            tenant,
            api_key,
            model,
            input_tokens=-1,
            output_tokens=1,
            total_tokens=0,
        )

    db_session.rollback()


def test_api_request_creation(db_session: Session) -> None:
    tenant = create_tenant(db_session)
    api_key = create_api_key(db_session, tenant)
    api_request = create_api_request(db_session, tenant, api_key)
    db_session.commit()

    assert api_request.tenant.id == tenant.id
    assert api_request.api_key.id == api_key.id
    assert api_request.status_code == 200
    assert api_request.latency_ms == 42


def test_api_request_rejects_invalid_status_code(db_session: Session) -> None:
    tenant = create_tenant(db_session)
    api_key = create_api_key(db_session, tenant)

    with pytest.raises(IntegrityError):
        create_api_request(db_session, tenant, api_key, status_code=700)

    db_session.rollback()


def test_api_request_rejects_negative_latency(db_session: Session) -> None:
    tenant = create_tenant(db_session)
    api_key = create_api_key(db_session, tenant)

    with pytest.raises(IntegrityError):
        create_api_request(db_session, tenant, api_key, latency_ms=-1)

    db_session.rollback()


def test_usage_and_request_logs_are_tenant_scoped(db_session: Session) -> None:
    first_tenant, first_key, first_model = _create_graph(db_session)
    second_tenant, second_key, second_model = _create_graph(db_session)

    create_usage_record(db_session, first_tenant, first_key, first_model)
    create_usage_record(db_session, second_tenant, second_key, second_model)
    create_api_request(db_session, first_tenant, first_key)
    create_api_request(db_session, second_tenant, second_key)
    db_session.commit()

    first_usage = db_session.scalars(
        select(UsageRecord).where(UsageRecord.tenant_id == first_tenant.id)
    ).all()
    first_requests = db_session.scalars(
        select(ApiRequest).where(ApiRequest.tenant_id == first_tenant.id)
    ).all()

    assert len(first_usage) == 1
    assert first_usage[0].tenant_id == first_tenant.id
    assert len(first_requests) == 1
    assert first_requests[0].tenant_id == first_tenant.id
