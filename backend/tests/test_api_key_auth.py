import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from app.auth.context import ApiKeyContext
from app.auth.dependencies import get_api_key_context, require_scope
from app.models import ApiKey, TenantStatus, UserStatus
from app.security.api_keys import generate_api_key, hash_api_key, parse_api_key
from tests.factories import create_tenant, create_user


def _credentials(raw_key: str) -> HTTPAuthorizationCredentials:
    return HTTPAuthorizationCredentials(scheme="Bearer", credentials=raw_key)


def _create_key(
    session: Session,
    tenant,
    user,
    *,
    raw_key: str | None = None,
    prefix: str | None = None,
    expires_at: datetime | None = None,
    revoked: bool = False,
    is_active: bool = True,
    scopes: tuple[str, ...] = ("models:read",),
) -> tuple[ApiKey, str]:
    raw_key = raw_key or generate_api_key().plaintext
    parsed = parse_api_key(raw_key)
    assert parsed is not None
    key = ApiKey(
        tenant_id=tenant.id,
        user_id=user.id if user is not None else None,
        name="test key",
        key_prefix=prefix or parsed[0],
        key_hash=hash_api_key(raw_key),
        scopes=list(scopes),
        expires_at=expires_at,
        revoked_at=datetime.now(timezone.utc) if revoked else None,
        is_active=is_active and not revoked,
    )
    session.add(key)
    session.commit()
    return key, raw_key


def test_valid_api_key_authentication(db_session: Session) -> None:
    tenant = create_tenant(db_session)
    user = create_user(db_session, tenant)
    key, raw_key = _create_key(
        db_session, tenant, user, scopes=("models:read", "gateway:invoke")
    )

    context = get_api_key_context(
        credentials=_credentials(raw_key), db=db_session
    )

    assert context.tenant_id == tenant.id
    assert context.user_id == user.id
    assert context.api_key_id == key.id
    assert context.has_scope("gateway:invoke")
    assert not context.has_scope("admin:everything")

    db_session.refresh(key)
    assert key.last_used_at is not None


def test_invalid_api_key_is_rejected(db_session: Session) -> None:
    with pytest.raises(HTTPException) as exc:
        get_api_key_context(
            credentials=_credentials("aig_live_unknownprefix_nottherealsecret"),
            db=db_session,
        )

    assert exc.value.status_code == 401


def test_malformed_api_key_is_rejected(db_session: Session) -> None:
    with pytest.raises(HTTPException) as exc:
        get_api_key_context(credentials=_credentials("not-a-key"), db=db_session)

    assert exc.value.status_code == 401


def test_expired_api_key_is_rejected(db_session: Session) -> None:
    tenant = create_tenant(db_session)
    user = create_user(db_session, tenant)
    _, raw_key = _create_key(
        db_session,
        tenant,
        user,
        expires_at=datetime.now(timezone.utc) - timedelta(minutes=1),
    )

    with pytest.raises(HTTPException) as exc:
        get_api_key_context(credentials=_credentials(raw_key), db=db_session)

    assert exc.value.status_code == 401


def test_revoked_api_key_is_rejected(db_session: Session) -> None:
    tenant = create_tenant(db_session)
    user = create_user(db_session, tenant)
    _, raw_key = _create_key(db_session, tenant, user, revoked=True)

    with pytest.raises(HTTPException) as exc:
        get_api_key_context(credentials=_credentials(raw_key), db=db_session)

    assert exc.value.status_code == 401


def test_api_key_with_inactive_user_is_rejected(db_session: Session) -> None:
    tenant = create_tenant(db_session)
    user = create_user(db_session, tenant)
    _, raw_key = _create_key(db_session, tenant, user)

    user.status = UserStatus.DISABLED
    db_session.commit()

    with pytest.raises(HTTPException) as exc:
        get_api_key_context(credentials=_credentials(raw_key), db=db_session)

    assert exc.value.status_code == 401


def test_api_key_with_inactive_tenant_is_rejected(db_session: Session) -> None:
    tenant = create_tenant(db_session)
    user = create_user(db_session, tenant)
    _, raw_key = _create_key(db_session, tenant, user)

    tenant.status = TenantStatus.SUSPENDED
    db_session.commit()

    with pytest.raises(HTTPException) as exc:
        get_api_key_context(credentials=_credentials(raw_key), db=db_session)

    assert exc.value.status_code == 401


def test_api_key_without_owner_is_rejected(db_session: Session) -> None:
    tenant = create_tenant(db_session)
    _, raw_key = _create_key(db_session, tenant, None)

    with pytest.raises(HTTPException) as exc:
        get_api_key_context(credentials=_credentials(raw_key), db=db_session)

    assert exc.value.status_code == 401


def test_duplicate_prefix_verifies_the_correct_key(db_session: Session) -> None:
    tenant = create_tenant(db_session)
    user = create_user(db_session, tenant)
    shared_prefix = "sharedprefix"  # 12 characters, same length as generated prefixes

    # Two distinct keys that genuinely share a public prefix.
    first_raw = f"aig_live_{shared_prefix}_secret-one"
    second_raw = f"aig_live_{shared_prefix}_secret-two"
    first, _ = _create_key(
        db_session, tenant, user, raw_key=first_raw, prefix=shared_prefix
    )
    second, _ = _create_key(
        db_session, tenant, user, raw_key=second_raw, prefix=shared_prefix
    )

    context = get_api_key_context(
        credentials=_credentials(second_raw), db=db_session
    )

    assert context.api_key_id == second.id
    assert context.api_key_id != first.id


def test_require_scope_enforces_least_privilege() -> None:
    checker = require_scope("gateway:invoke")
    ids = {
        "tenant_id": uuid.uuid4(),
        "user_id": uuid.uuid4(),
        "api_key_id": uuid.uuid4(),
    }

    read_only = ApiKeyContext(scopes=frozenset({"models:read"}), **ids)
    with pytest.raises(HTTPException) as exc:
        checker(context=read_only)
    assert exc.value.status_code == 403

    authorized = ApiKeyContext(scopes=frozenset({"gateway:invoke"}), **ids)
    assert checker(context=authorized) is authorized
