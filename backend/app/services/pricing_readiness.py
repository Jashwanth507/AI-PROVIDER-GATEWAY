"""Production pricing activation readiness (read-only report).

Operators run this before activating production pricing/wallets. It never
invents prices and never activates anything: it reports, per active
catalogue model, whether a versioned developer price exists, whether its
currency matches existing wallet currencies, whether provider-cost rates
are configured, and whether the provider type has credentials configured.
"""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import Model, Provider, Wallet
from app.services.pricing import get_active_price


def _configured_provider_types() -> set[str]:
    configured: set[str] = set()
    if settings.tb_api_key.get_secret_value():
        configured.add("top_billing")
    if settings.gemini_api_key.get_secret_value():
        configured.add("gemini")
    if settings.openai_api_key.get_secret_value():
        configured.add("openai")
    if settings.anthropic_api_key.get_secret_value():
        configured.add("anthropic")
    return configured


def pricing_readiness(session: Session) -> dict:
    wallet_currencies = {
        row[0]
        for row in session.execute(select(Wallet.currency).distinct()).all()
        if row[0]
    }
    configured_types = _configured_provider_types()

    rows = session.execute(
        select(Model, Provider)
        .join(Provider, Model.provider_id == Provider.id)
        .where(Model.is_active.is_(True))
        .order_by(Provider.provider_type, Model.model_name)
    ).all()

    models: list[dict] = []
    ready_count = 0
    for model, provider in rows:
        price = get_active_price(session, model.id)
        issues: list[str] = []
        warnings: list[str] = []
        if price is None:
            issues.append("no_active_developer_price")
        else:
            if wallet_currencies and price.currency not in wallet_currencies:
                issues.append("price_currency_not_in_wallet_currencies")
            if (
                price.provider_input_cost_per_million is None
                or price.provider_output_cost_per_million is None
            ):
                warnings.append("provider_cost_rates_not_configured")
        if provider.provider_type not in configured_types:
            issues.append("provider_credentials_not_configured")
        if provider.status.value != "active":
            issues.append("provider_not_active")

        ready = not issues
        ready_count += int(ready)
        models.append(
            {
                "model_id": str(model.id),
                "model_name": model.model_name,
                "provider_type": provider.provider_type,
                "price_configured": price is not None,
                "currency": price.currency if price else None,
                "pricing_version": price.version if price else None,
                "input_price_per_million": (
                    str(price.input_price_per_million) if price else None
                ),
                "output_price_per_million": (
                    str(price.output_price_per_million) if price else None
                ),
                "input_price_per_token": (
                    format(
                        (price.input_price_per_million / Decimal("1000000")).normalize(),
                        "f",
                    )
                    if price
                    else None
                ),
                "output_price_per_token": (
                    format(
                        (price.output_price_per_million / Decimal("1000000")).normalize(),
                        "f",
                    )
                    if price
                    else None
                ),
                "effective_from": price.effective_from.isoformat() if price else None,
                # Price-version creation time: the last time this rate was
                # verified/published by an administrator.
                "last_verified_at": price.created_at.isoformat() if price else None,
                "provider_costs_configured": bool(
                    price
                    and price.provider_input_cost_per_million is not None
                    and price.provider_output_cost_per_million is not None
                ),
                "ready": ready,
                "issues": issues,
                "warnings": warnings,
            }
        )

    return {
        "wallet_currencies": sorted(wallet_currencies),
        "models_total": len(models),
        "models_ready": ready_count,
        "models_blocked": len(models) - ready_count,
        "models": models,
    }
