"""Central model catalogue: synchronization, queries and admin mutations.

The catalogue reuses the existing ``providers`` and ``models`` tables. Sync
never invents metadata: unknown values stay NULL, pricing is never touched, and
models are never deleted.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.integrations.top_billing.client import TopBillingClient
from app.integrations.top_billing.errors import TopBillingError
from app.models import Model, Provider, ProviderStatus
from app.providers.errors import ProviderError
from app.providers.gemini import GeminiProvider
from app.services import pricing as pricing_service

logger = logging.getLogger(__name__)


class ProviderNotFoundError(LookupError):
    pass


class ModelNotFoundError(LookupError):
    pass


class ModelAlreadyExistsError(ValueError):
    pass


@dataclass
class SyncReport:
    provider: str
    status: str
    models_seen: int = 0
    created: int = 0
    updated: int = 0
    message: str | None = None
    synced_at: datetime | None = None


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _is_production() -> bool:
    return settings.app_env.strip().lower() == "production"


def _get_or_create_provider(
    session: Session,
    *,
    name: str,
    provider_type: str,
    base_url: str | None,
    priority: int,
    is_mock: bool,
) -> Provider:
    provider = session.scalar(select(Provider).where(Provider.name == name))
    if provider is None:
        provider = Provider(
            name=name,
            provider_type=provider_type,
            base_url=base_url,
            priority=priority,
            is_mock=is_mock,
            status=ProviderStatus.ACTIVE,
        )
        session.add(provider)
        session.flush()
    else:
        provider.provider_type = provider_type
        provider.is_mock = is_mock
        if base_url:
            provider.base_url = base_url
    return provider


def _upsert_model(
    session: Session,
    provider: Provider,
    *,
    model_name: str,
    display_name: str | None,
    capabilities: list[str] | None = None,
    input_modalities: list[str] | None = None,
    output_modalities: list[str] | None = None,
    context_window: int | None = None,
    max_output_tokens: int | None = None,
    supports_streaming: bool | None = None,
    is_active: bool = True,
    provider_metadata: dict | None = None,
) -> tuple[Model, bool]:
    """Insert or update one model without deleting or repricing anything."""
    model = session.scalar(
        select(Model).where(
            Model.provider_id == provider.id,
            Model.model_name == model_name,
        )
    )
    created = model is None
    if model is None:
        model = Model(
            provider_id=provider.id,
            model_name=model_name,
            display_name=display_name or model_name,
            is_active=is_active,
        )
        session.add(model)

    if display_name:
        model.display_name = display_name
    model.public_model_id = model.public_model_id or model_name
    if capabilities is not None:
        model.capabilities = list(capabilities)
    if input_modalities is not None:
        model.input_modalities = list(input_modalities)
    if output_modalities is not None:
        model.output_modalities = list(output_modalities)
    if context_window is not None:
        model.context_window = context_window
    if max_output_tokens is not None:
        model.max_output_tokens = max_output_tokens
    if supports_streaming is not None:
        model.supports_streaming = supports_streaming
    if provider_metadata is not None:
        model.provider_metadata = provider_metadata
    # NOTE: is_active is set only at creation (above). Re-syncs must preserve
    # admin activation/deactivation instead of clobbering it every run.

    session.flush()
    return model, created


def _cost(pricing: dict | None, key: str) -> Decimal | None:
    value = (pricing or {}).get(key)
    if value is None or isinstance(value, bool):
        return None
    try:
        cost = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return cost if cost.is_finite() and cost >= 0 else None


def _price_from_top_billing_cost(
    session: Session, model: Model, pricing: dict | None
) -> bool:
    """Give a Top Billing model its first sell price: TB cost x PRICING_MARKUP.

    Only when Top Billing publishes both per-1M costs and the model has no
    active price yet, so prices an admin set are never overwritten. The TB
    cost is kept as the provider cost for margin reporting.
    """
    input_cost = _cost(pricing, "input_per_million")
    output_cost = _cost(pricing, "output_per_million")
    if input_cost is None or output_cost is None:
        return False
    session.flush()
    if pricing_service.get_active_price(session, model.id) is not None:
        return False
    markup = Decimal(str(settings.pricing_markup))
    quantum = Decimal("0.000001")
    pricing_service.configure_model_price(
        session,
        model_id=model.id,
        input_price_per_million=(input_cost * markup).quantize(quantum, ROUND_HALF_UP),
        output_price_per_million=(output_cost * markup).quantize(quantum, ROUND_HALF_UP),
        currency="INR",
        provider_input_cost_per_million=input_cost,
        provider_output_cost_per_million=output_cost,
    )
    return True


async def sync_top_billing_catalogue(
    session: Session, client: TopBillingClient
) -> SyncReport:
    """Synchronize the real Top Billing model list into the catalogue."""
    now = _utcnow()
    provider = _get_or_create_provider(
        session,
        name="Top Billing",
        provider_type="top_billing",
        base_url=settings.tb_base_url,
        priority=10,
        is_mock=False,
    )

    try:
        result = await client.list_all_models()
    except TopBillingError as exc:
        session.rollback()
        logger.warning("Top Billing catalogue sync failed: %s", type(exc).__name__)
        return SyncReport(
            provider="top_billing",
            status="error",
            message=type(exc).__name__,
        )

    created = updated = priced = 0
    for item in result.models:
        capabilities = list(item.capabilities)
        _model, was_created = _upsert_model(
            session,
            provider,
            model_name=item.id,
            display_name=item.display_name,
            capabilities=capabilities or None,
            context_window=item.context_window,
            max_output_tokens=item.max_output_tokens,
            supports_streaming="streaming" in capabilities,
            is_active=True,
            provider_metadata=(
                {
                    **({"owned_by": item.owned_by} if item.owned_by else {}),
                    **({"pricing": item.pricing} if item.pricing else {}),
                }
                or None
            ),
        )
        created += int(was_created)
        updated += int(not was_created)
        priced += int(_price_from_top_billing_cost(session, _model, item.pricing))

    # Do not force provider ACTIVE: preserve admin-disabled state across
    # syncs (new providers are created ACTIVE in _get_or_create_provider).
    provider.last_synced_at = now

    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        return SyncReport(
            provider="top_billing",
            status="error",
            message="Catalogue constraint conflict",
        )

    return SyncReport(
        provider="top_billing",
        status="synced",
        models_seen=len(result.models),
        created=created,
        updated=updated,
        message=(
            f"Priced {priced} new model(s) at Top Billing cost x {settings.pricing_markup}"
            if priced
            else None
        ),
        synced_at=now,
    )


async def sync_gemini_catalogue(
    session: Session, gemini: GeminiProvider
) -> SyncReport:
    """Synchronize Gemini models, registered inactive until live-verified."""
    if not gemini.is_configured():
        return SyncReport(
            provider="gemini",
            status="skipped",
            message="GEMINI_API_KEY is not configured",
        )

    now = _utcnow()
    provider = _get_or_create_provider(
        session,
        name="Gemini",
        provider_type="gemini",
        base_url=settings.gemini_base_url,
        priority=20,
        is_mock=False,
    )

    try:
        models = await gemini.list_models()
    except ProviderError as exc:
        session.rollback()
        logger.warning("Gemini catalogue sync failed: %s", type(exc).__name__)
        return SyncReport(
            provider="gemini",
            status="error",
            message=type(exc).__name__,
        )

    created = updated = 0
    for item in models:
        model_name = item.name.removeprefix("models/")
        if not model_name:
            continue
        _model, was_created = _upsert_model(
            session,
            provider,
            model_name=model_name,
            display_name=item.display_name,
            capabilities=item.supported_generation_methods or None,
            context_window=item.input_token_limit,
            max_output_tokens=item.output_token_limit,
            # The adapter streams via streamGenerateContent?alt=sse, which
            # Google does not list separately in supportedGenerationMethods
            # (verified live: every listed model advertises generateContent).
            supports_streaming=(
                "generateContent" in (item.supported_generation_methods or [])
            ),
            # Not production-available until an admin activates the model.
            is_active=False,
            provider_metadata=(
                {"description": item.description} if item.description else None
            ),
        )
        created += int(was_created)
        updated += int(not was_created)

    provider.last_synced_at = now

    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        return SyncReport(
            provider="gemini",
            status="error",
            message="Catalogue constraint conflict",
        )

    return SyncReport(
        provider="gemini",
        status="synced",
        models_seen=len(models),
        created=created,
        updated=updated,
        message="Models registered inactive until an administrator activates them",
        synced_at=now,
    )


def sync_mock_catalogue(session: Session) -> list[SyncReport]:
    """Register clearly-labelled mock catalogue entries (dev/test only)."""
    if _is_production():
        return [
            SyncReport(
                provider=name,
                status="skipped",
                message="Mock providers are disabled in production",
            )
            for name in ("openai", "anthropic")
        ]

    now = _utcnow()
    reports: list[SyncReport] = []

    for provider_type, label in (("openai", "OpenAI"), ("anthropic", "Anthropic")):
        provider = _get_or_create_provider(
            session,
            name=f"{label} (mock)",
            provider_type=provider_type,
            base_url=None,
            priority=1000,
            is_mock=True,
        )
        _, created = _upsert_model(
            session,
            provider,
            model_name=f"mock-{provider_type}-chat",
            display_name=f"{label} Mock (development only)",
            capabilities=["chat"],
            supports_streaming=False,
            is_active=True,
        )
        provider.last_synced_at = now
        reports.append(
            SyncReport(
                provider=provider_type,
                status="synced",
                models_seen=1,
                created=int(created),
                updated=int(not created),
                message="MOCK model for development/testing only",
                synced_at=now,
            )
        )

    session.commit()
    return reports


async def sync_all_catalogues(
    session: Session,
    *,
    top_billing: TopBillingClient,
    gemini: GeminiProvider,
) -> list[SyncReport]:
    reports = [
        await sync_top_billing_catalogue(session, top_billing),
        await sync_gemini_catalogue(session, gemini),
    ]
    reports.extend(sync_mock_catalogue(session))
    return reports


def list_public_catalogue(
    session: Session,
    *,
    capability: str | None = None,
    streaming: bool | None = None,
) -> list[Model]:
    """Enabled models on active providers; mocks hidden in production.

    Optional discovery filters: ``capability`` requires the exact
    capability string in the model's advertised capabilities;
    ``streaming`` requires the verified streaming flag to match.
    """
    statement = (
        select(Model)
        .join(Provider)
        .where(
            Model.is_active.is_(True),
            Provider.status == ProviderStatus.ACTIVE,
        )
    )
    if _is_production():
        statement = statement.where(Provider.is_mock.is_(False))
    statement = statement.order_by(Provider.priority, Model.model_name)
    models = list(session.scalars(statement).all())
    if capability is not None:
        models = [
            m for m in models if capability in (m.capabilities or [])
        ]
    if streaming is not None:
        models = [m for m in models if m.supports_streaming is streaming]
    return models


def list_admin_catalogue(session: Session) -> list[Model]:
    return list(
        session.scalars(
            select(Model).join(Provider).order_by(Provider.name, Model.model_name)
        ).all()
    )


def list_providers(session: Session) -> list[Provider]:
    return list(
        session.scalars(
            select(Provider).order_by(Provider.priority, Provider.name)
        ).all()
    )


def create_catalogue_model(
    session: Session,
    *,
    provider_id: uuid.UUID,
    model_name: str,
    display_name: str,
    capabilities: list[str],
    context_window: int | None,
    max_output_tokens: int | None,
    input_price: Decimal | None,
    output_price: Decimal | None,
    supports_streaming: bool,
    is_active: bool,
    input_modalities: list[str] | None = None,
    output_modalities: list[str] | None = None,
    public_model_id: str | None = None,
) -> Model:
    if session.get(Provider, provider_id) is None:
        raise ProviderNotFoundError(str(provider_id))

    if (
        session.scalar(
            select(Model.id).where(
                Model.provider_id == provider_id,
                Model.model_name == model_name,
            )
        )
        is not None
    ):
        raise ModelAlreadyExistsError(model_name)

    model = Model(
        provider_id=provider_id,
        model_name=model_name,
        public_model_id=public_model_id or model_name,
        display_name=display_name,
        capabilities=capabilities,
        input_modalities=input_modalities,
        output_modalities=output_modalities,
        context_window=context_window,
        max_output_tokens=max_output_tokens,
        input_price=input_price,
        output_price=output_price,
        supports_streaming=supports_streaming,
        is_active=is_active,
    )
    session.add(model)
    # Flush only: the caller commits once, together with its audit-log row,
    # so the change and its audit entry land in one transaction.
    try:
        session.flush()
    except IntegrityError as exc:
        session.rollback()
        raise ModelAlreadyExistsError(model_name) from exc
    session.refresh(model)
    return model


def update_catalogue_model(
    session: Session, model_id: uuid.UUID, changes: dict
) -> Model:
    model = session.get(Model, model_id)
    if model is None:
        raise ModelNotFoundError(str(model_id))

    for field, value in changes.items():
        setattr(model, field, value)

    # Flush only: the caller commits once, together with its audit-log row,
    # so the change and its audit entry land in one transaction.
    try:
        session.flush()
    except IntegrityError as exc:
        session.rollback()
        raise ModelAlreadyExistsError(model.model_name) from exc
    session.refresh(model)
    return model
