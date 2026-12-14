import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.tenant import set_tenant_context
from app.models import TenantStatus, User
from app.security.api_keys import generate_api_key, verify_api_key
from tests.factories import create_api_key, create_tenant, create_user


def test_create_tenant(db_session: Session) -> None:
    tenant = create_tenant(db_session, name="Acme", slug="acme")
    db_session.commit()

    assert tenant.id is not None
    assert tenant.slug == "acme"
    assert tenant.status == TenantStatus.ACTIVE
    assert tenant.created_at is not None
    assert tenant.updated_at is not None


def test_tenant_slug_is_unique(db_session: Session) -> None:
    create_tenant(db_session, slug="duplicate")
    db_session.commit()

    with pytest.raises(IntegrityError):
        create_tenant(db_session, slug="duplicate")

    db_session.rollback()


def test_user_belongs_to_tenant(db_session: Session) -> None:
    tenant = create_tenant(db_session)
    user = create_user(db_session, tenant, email="dev@example.com")
    db_session.commit()

    assert user.tenant.id == tenant.id
    assert tenant.users == [user]


def test_user_email_is_unique_per_tenant(db_session: Session) -> None:
    tenant = create_tenant(db_session)
    create_user(db_session, tenant, email="same@example.com")
    db_session.commit()

    with pytest.raises(IntegrityError):
        create_user(db_session, tenant, email="same@example.com")

    db_session.rollback()


def test_email_is_globally_unique_across_tenants(db_session: Session) -> None:
    # Login is email-based, so an email identifies exactly one user even
    # though users are tenant-owned.
    first_tenant = create_tenant(db_session)
    second_tenant = create_tenant(db_session)

    create_user(db_session, first_tenant, email="same@example.com")

    with pytest.raises(IntegrityError):
        create_user(db_session, second_tenant, email="same@example.com")

    db_session.rollback()


def test_api_key_hash_is_unique_and_plaintext_is_not_stored(
    db_session: Session,
) -> None:
    tenant = create_tenant(db_session)
    material = generate_api_key()
    api_key = create_api_key(
        db_session,
        tenant,
        key_hash=material.key_hash,
        key_prefix=material.prefix,
    )
    db_session.commit()

    assert api_key.key_hash == material.key_hash
    assert material.plaintext != api_key.key_hash
    assert material.plaintext not in api_key.key_prefix
    assert verify_api_key(material.plaintext, api_key.key_hash)

    with pytest.raises(IntegrityError):
        create_api_key(db_session, tenant, key_hash=material.key_hash)

    db_session.rollback()


def test_tenant_scoped_queries_do_not_cross_tenants(db_session: Session) -> None:
    first_tenant = create_tenant(db_session)
    second_tenant = create_tenant(db_session)
    create_user(db_session, first_tenant, email="first@example.com")
    create_user(db_session, second_tenant, email="second@example.com")
    db_session.commit()

    first_tenant_users = db_session.scalars(
        select(User).where(User.tenant_id == first_tenant.id)
    ).all()

    assert [user.email for user in first_tenant_users] == ["first@example.com"]


def test_set_tenant_context_is_safe_on_sqlite(db_session: Session) -> None:
    # The helper issues set_config only on PostgreSQL; SQLite is a no-op.
    set_tenant_context(db_session, uuid.uuid4())
