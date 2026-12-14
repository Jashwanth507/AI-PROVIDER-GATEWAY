import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.context import UserContext
from app.auth.dependencies import get_current_user
from app.auth.scoping import tenant_scoped
from app.db.session import get_db
from app.models import ApiKey, UserRole
from app.schemas.api_key import (
    ApiKeyCreateRequest,
    ApiKeyCreatedResponse,
    ApiKeyResponse,
)
from app.security.api_keys import generate_api_key

router = APIRouter(prefix="/api-keys", tags=["api-keys"])


@router.post(
    "",
    response_model=ApiKeyCreatedResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create an API key (the full key is returned only once)",
)
def create_api_key(
    payload: ApiKeyCreateRequest,
    context: UserContext = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ApiKeyCreatedResponse:
    material = generate_api_key()

    api_key = ApiKey(
        tenant_id=context.tenant_id,
        user_id=context.user_id,
        name=payload.name,
        key_prefix=material.prefix,
        key_hash=material.key_hash,
        scopes=payload.scopes,
        expires_at=payload.expires_at,
        daily_spend_cap=payload.daily_spend_cap,
        monthly_spend_cap=payload.monthly_spend_cap,
        allowed_ips=payload.allowed_ips,
        is_active=True,
    )
    db.add(api_key)
    db.commit()
    db.refresh(api_key)

    metadata = ApiKeyResponse.model_validate(api_key).model_dump()
    return ApiKeyCreatedResponse(**metadata, api_key=material.plaintext)


@router.get(
    "",
    response_model=list[ApiKeyResponse],
    summary="List API keys for the authenticated tenant",
)
def list_api_keys(
    context: UserContext = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ApiKey]:
    statement = tenant_scoped(select(ApiKey), ApiKey.tenant_id, context.tenant_id)

    # Developers only see their own keys; tenant admins see the whole tenant.
    if context.role == UserRole.DEVELOPER.value:
        statement = statement.where(ApiKey.user_id == context.user_id)

    statement = statement.order_by(ApiKey.created_at.desc())
    return list(db.scalars(statement).all())


@router.delete(
    "/{key_id}",
    response_model=ApiKeyResponse,
    summary="Revoke an API key (soft delete)",
)
def revoke_api_key(
    key_id: uuid.UUID,
    context: UserContext = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ApiKey:
    statement = tenant_scoped(
        select(ApiKey).where(ApiKey.id == key_id),
        ApiKey.tenant_id,
        context.tenant_id,
    )
    api_key = db.scalar(statement)

    # 404 for other tenants so key ids cannot be probed across tenants.
    if api_key is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="API key not found"
        )

    if (
        context.role == UserRole.DEVELOPER.value
        and api_key.user_id != context.user_id
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You cannot revoke this API key",
        )

    # Never delete the row: revocation is recorded and reversible in the audit trail.
    if api_key.revoked_at is None:
        api_key.revoked_at = datetime.now(timezone.utc)
        api_key.is_active = False
        db.commit()
        db.refresh(api_key)

        from app.services import webhooks as _webhooks

        _webhooks.deliver_event(
            db,
            tenant_id=api_key.tenant_id,
            event_type="api_key.revoked",
            data={"api_key_id": str(api_key.id), "name": api_key.name},
            dedup_key=f"key:{api_key.id}:{api_key.revoked_at.isoformat()}",
        )

    return api_key
