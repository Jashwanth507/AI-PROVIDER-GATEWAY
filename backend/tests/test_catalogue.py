from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import RoutingStrategy
from tests.factories import (
    create_model,
    create_provider,
    create_routing_rule,
    create_tenant,
)


def test_provider_and_model_relationship(db_session: Session) -> None:
    provider = create_provider(db_session, name="Mock Provider")
    model = create_model(db_session, provider, model_name="mock-model")
    db_session.commit()

    assert model.provider.id == provider.id
    assert provider.models == [model]
    assert model.input_price == Decimal("0.5")
    assert isinstance(model.input_price, Decimal)


def test_model_name_is_unique_per_provider(db_session: Session) -> None:
    provider = create_provider(db_session)
    create_model(db_session, provider, model_name="shared")
    db_session.commit()

    with pytest.raises(IntegrityError):
        create_model(db_session, provider, model_name="shared")

    db_session.rollback()


def test_same_model_name_is_allowed_for_different_providers(
    db_session: Session,
) -> None:
    first_provider = create_provider(db_session)
    second_provider = create_provider(db_session)

    create_model(db_session, first_provider, model_name="shared")
    create_model(db_session, second_provider, model_name="shared")
    db_session.commit()


def test_routing_rule_relationships(db_session: Session) -> None:
    tenant = create_tenant(db_session)
    provider = create_provider(db_session)
    model = create_model(db_session, provider)
    rule = create_routing_rule(
        db_session, tenant, model, provider, strategy=RoutingStrategy.FALLBACK
    )
    db_session.commit()

    assert rule.tenant.id == tenant.id
    assert rule.model.id == model.id
    assert rule.provider.id == provider.id
    assert tenant.routing_rules == [rule]
    assert model.routing_rules == [rule]


def test_routing_rule_is_unique_per_tenant_model_provider(
    db_session: Session,
) -> None:
    tenant = create_tenant(db_session)
    provider = create_provider(db_session)
    model = create_model(db_session, provider)
    create_routing_rule(db_session, tenant, model, provider)
    db_session.commit()

    with pytest.raises(IntegrityError):
        create_routing_rule(db_session, tenant, model, provider)

    db_session.rollback()


def test_provider_with_models_cannot_be_deleted(db_session: Session) -> None:
    provider = create_provider(db_session)
    create_model(db_session, provider)
    db_session.commit()

    db_session.delete(provider)
    with pytest.raises(IntegrityError):
        db_session.commit()

    db_session.rollback()
