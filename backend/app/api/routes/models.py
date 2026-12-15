"""Model catalogue endpoints: public listing and super-admin management."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.auth.context import ApiKeyContext, UserContext
from app.auth.dependencies import require_scope, require_super_admin
from app.auth.scopes import Scope
from app.db.session import get_db
from app.integrations.top_billing.client import TopBillingClient
from app.integrations.top_billing.dependency import get_top_billing_client
from app.models import Model
from app.models import Provider, ProviderStatus
from app.providers.dependencies import get_gemini_provider
from app.providers.gemini import GeminiProvider
from app.schemas.admin import AdminProviderUpdateRequest
from app.schemas.catalogue import (
    AdminModelCreate,
    AdminModelUpdate,
    ModelListResponse,
    ModelOut,
    ProviderOut,
    SyncReportOut,
    SyncResponseOut,
)
from app.services import catalogue as catalogue_service
from app.services import audit as audit_service
from app.services.catalogue import (
    ModelAlreadyExistsError,
    ModelNotFoundError,
    ProviderNotFoundError,
)

public_router = APIRouter(prefix="/v1", tags=["models"])
admin_router = APIRouter(prefix="/admin", tags=["admin"])


def _model_out(model: Model) -> ModelOut:
    provider = model.provider
    metadata = model.provider_metadata or {}
    description = metadata.get("description") if isinstance(metadata, dict) else None
    return ModelOut(
        id=model.id,
        provider_id=model.provider_id,
        provider_name=provider.name,
        provider_type=provider.provider_type,
        provider_is_mock=provider.is_mock,
        model_name=model.model_name,
        public_model_id=model.public_model_id,
        display_name=model.display_name,
        description=description if isinstance(description, str) else None,
        capabilities=model.capabilities,
        input_modalities=model.input_modalities,
        output_modalities=model.output_modalities,
        context_window=model.context_window,
        max_output_tokens=model.max_output_tokens,
        input_price=model.input_price,
        output_price=model.output_price,
        supports_streaming=model.supports_streaming,
        is_active=model.is_active,
        created_at=model.created_at,
        updated_at=model.updated_at,
    )


def _provider_out(provider) -> ProviderOut:
    return ProviderOut(
        id=provider.id,
        name=provider.name,
        provider_type=provider.provider_type,
        status=provider.status.value,
        is_mock=provider.is_mock,
        priority=provider.priority,
        last_synced_at=provider.last_synced_at,
    )


@public_router.get(
    "/models",
    response_model=ModelListResponse,
    summary="List enabled models in the catalogue",
)
def list_models(
    capability: str | None = None,
    streaming: bool | None = None,
    _: ApiKeyContext = Depends(require_scope(Scope.MODELS_READ.value)),
    db: Session = Depends(get_db),
) -> ModelListResponse:
    models = catalogue_service.list_public_catalogue(
        db, capability=capability, streaming=streaming
    )
    return ModelListResponse(data=[_model_out(model) for model in models])


@admin_router.get(
    "/models",
    response_model=list[ModelOut],
    summary="List every catalogue model (including inactive)",
)
def admin_list_models(
    _: UserContext = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> list[ModelOut]:
    return [
        _model_out(model) for model in catalogue_service.list_admin_catalogue(db)
    ]


@admin_router.post(
    "/models",
    response_model=ModelOut,
    status_code=status.HTTP_201_CREATED,
    summary="Add a model to the catalogue",
)
def admin_create_model(
    payload: AdminModelCreate,
    admin: UserContext = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> ModelOut:
    try:
        model = catalogue_service.create_catalogue_model(
            db, **payload.model_dump()
        )
    except ProviderNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Provider not found"
        ) from exc
    except ModelAlreadyExistsError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Model already exists for this provider",
        ) from exc
    audit_service.record_audit(
        db,
        actor=admin,
        action="model.create",
        target_type="model",
        target_id=str(model.id),
        after={
            "model_name": model.model_name,
            "provider_id": str(model.provider_id),
            "is_active": model.is_active,
        },
    )
    db.commit()
    return _model_out(model)


@admin_router.patch(
    "/models/{model_id}",
    response_model=ModelOut,
    summary="Update catalogue model metadata or availability",
)
def admin_update_model(
    model_id: uuid.UUID,
    payload: AdminModelUpdate,
    admin: UserContext = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> ModelOut:
    changes = payload.model_dump(exclude_unset=True)
    existing = db.get(Model, model_id)
    before = (
        {field: str(getattr(existing, field)) for field in changes}
        if existing is not None
        else None
    )
    try:
        model = catalogue_service.update_catalogue_model(
            db, model_id, payload.model_dump(exclude_unset=True)
        )
    except ModelNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Model not found"
        ) from exc
    except ModelAlreadyExistsError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Model update violates a catalogue constraint",
        ) from exc
    audit_service.record_audit(
        db,
        actor=admin,
        action="model.update",
        target_type="model",
        target_id=str(model.id),
        before=before,
        after={field: str(getattr(model, field)) for field in changes},
    )
    db.commit()
    return _model_out(model)


@admin_router.get(
    "/providers",
    response_model=list[ProviderOut],
    summary="List providers and their catalogue sync state",
)
def admin_list_providers(
    _: UserContext = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> list[ProviderOut]:
    return [
        _provider_out(provider)
        for provider in catalogue_service.list_providers(db)
    ]


@admin_router.patch(
    "/providers/{provider_id}",
    response_model=ProviderOut,
    summary="Enable or disable a provider (super-admin, audited)",
)
def admin_update_provider(
    provider_id: uuid.UUID,
    payload: AdminProviderUpdateRequest,
    admin: UserContext = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> ProviderOut:
    provider = db.get(Provider, provider_id)
    if provider is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Provider not found"
        )
    before = {"status": provider.status.value}
    provider.status = ProviderStatus(payload.status)
    audit_service.record_audit(
        db,
        actor=admin,
        action="provider.update",
        target_type="provider",
        target_id=str(provider.id),
        before=before,
        after={"status": provider.status.value},
    )
    db.commit()
    db.refresh(provider)
    return _provider_out(provider)


@admin_router.post(
    "/providers/sync",
    response_model=SyncResponseOut,
    summary="Synchronize provider catalogues",
)
async def admin_sync_providers(
    admin: UserContext = Depends(require_super_admin),
    db: Session = Depends(get_db),
    top_billing: TopBillingClient = Depends(get_top_billing_client),
    gemini: GeminiProvider = Depends(get_gemini_provider),
) -> SyncResponseOut:
    reports = await catalogue_service.sync_all_catalogues(
        db, top_billing=top_billing, gemini=gemini
    )
    audit_service.record_audit(
        db,
        actor=admin,
        action="provider.sync",
        target_type="provider",
        target_id="all",
        after={"reports": [str(report.__dict__) for report in reports][:20]},
    )
    db.commit()
    return SyncResponseOut(
        results=[SyncReportOut(**report.__dict__) for report in reports]
    )
