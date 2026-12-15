"""Platform routing configuration (singleton) and admin overview."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Model, Provider, RoutingConfig
from app.models.enums import ProviderStatus

VALID_STRATEGIES = ("priority", "cheapest", "fallback")


def get_or_create_config(session: Session) -> RoutingConfig:
    config = session.scalar(
        select(RoutingConfig).order_by(RoutingConfig.created_at.asc()).limit(1)
    )
    if config is None:
        config = RoutingConfig(
            default_strategy="priority", enabled=True, provider_order={}
        )
        session.add(config)
        session.flush()
    return config


def routing_overview(session: Session) -> dict[str, Any]:
    """Models, their providers and the effective order used by the engine."""
    config = get_or_create_config(session)
    rows = session.execute(
        select(Model, Provider)
        .join(Provider, Model.provider_id == Provider.id)
        .order_by(Model.model_name, Provider.name)
    ).all()

    grouped: dict[str, list[tuple[Model, Provider]]] = {}
    for model, provider in rows:
        grouped.setdefault(model.model_name, []).append((model, provider))

    configured_order = {
        str(name): [str(provider_id) for provider_id in ids]
        for name, ids in (config.provider_order or {}).items()
    }

    models: list[dict[str, Any]] = []
    for name in sorted(grouped):
        entries = grouped[name]
        by_provider = {str(provider.id): (model, provider) for model, provider in entries}
        ordered = [pid for pid in configured_order.get(name, []) if pid in by_provider]
        ordered += [pid for pid in by_provider if pid not in ordered]

        providers = []
        for pid in ordered:
            model, provider = by_provider[pid]
            providers.append(
                {
                    "provider_id": provider.id,
                    "provider_name": provider.name,
                    "provider_type": provider.provider_type,
                    "provider_status": provider.status.value,
                    "model_id": model.id,
                    "model_active": model.is_active,
                    "priority": provider.priority,
                    "preview_eligible": provider.status is ProviderStatus.ACTIVE
                    and model.is_active,
                }
            )
        preview = next(
            (entry["provider_id"] for entry in providers if entry["preview_eligible"]),
            None,
        )
        models.append(
            {
                "model_name": name,
                "providers": providers,
                "provider_order": [uuid.UUID(pid) for pid in ordered],
                "preview_provider_id": preview,
            }
        )

    return {
        "default_strategy": config.default_strategy,
        "enabled": config.enabled,
        "updated_at": config.updated_at,
        "models": models,
    }


def update_config(
    session: Session,
    *,
    default_strategy: str,
    enabled: bool,
    provider_order: dict[str, list[uuid.UUID]],
) -> RoutingConfig:
    if default_strategy not in VALID_STRATEGIES:
        raise ValueError(f"Unknown strategy: {default_strategy}")
    config = get_or_create_config(session)
    config.default_strategy = default_strategy
    config.enabled = enabled
    config.provider_order = {
        name: [str(provider_id) for provider_id in ids]
        for name, ids in provider_order.items()
    }
    session.flush()
    return config
