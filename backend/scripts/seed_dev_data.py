"""Development seed data: admin, user, funded wallet, mock providers, usage.

Usage (from backend/, against a DEVELOPMENT/STAGING database only):

    python scripts/seed_dev_data.py --yes

Safety:
- Refuses to run when APP_ENV=production.
- Idempotent: fixed emails/slugs/names/operation ids; re-running adds nothing.
- Makes no provider calls and no payments (mock providers only).
- Never prints secrets: the generated dev API key is written to the
  gitignored ``backend/.dev-seed.json`` (delete it when done).
"""

from __future__ import annotations

import argparse
import json
import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.db.session import session_scope  # noqa: E402
from app.models import (  # noqa: E402
    ApiKey,
    ApiRequest,
    Model,
    Provider,
    RoutingRule,
    Tenant,
    TenantStatus,
    UsageRecord,
    User,
    UserRole,
    UserStatus,
)
from app.auth.passwords import hash_password  # noqa: E402
from app.models.enums import ProviderStatus, RoutingStrategy  # noqa: E402
from app.security.api_keys import generate_api_key  # noqa: E402
from app.services import wallet as wallet_service  # noqa: E402
from app.services import pricing as pricing_service  # noqa: E402

DEV_PASSWORD = "DevPassword123!"  # noqa: S105 - local development only
KEY_FILE = Path(__file__).resolve().parents[1] / ".dev-seed.json"


def _tenant(session) -> Tenant:
    tenant = session.scalar(select(Tenant).where(Tenant.slug == "demo"))
    if tenant is None:
        tenant = Tenant(name="Demo Tenant", slug="demo", status=TenantStatus.ACTIVE)
        session.add(tenant)
        session.flush()
    return tenant


def _user(session, tenant: Tenant, email: str, role: UserRole) -> User:
    user = session.scalar(select(User).where(User.email == email))
    if user is None:
        user = User(
            tenant_id=tenant.id,
            email=email,
            full_name=email.split("@")[0].title(),
            role=role,
            status=UserStatus.ACTIVE,
            password_hash=hash_password(DEV_PASSWORD),
        )
        session.add(user)
        session.flush()
    return user


def _provider(session, name: str, priority: int) -> Provider:
    provider = session.scalar(select(Provider).where(Provider.name == name))
    if provider is None:
        provider = Provider(
            name=name,
            provider_type="mock",
            base_url="https://example.invalid",
            status=ProviderStatus.ACTIVE,
            priority=priority,
            timeout_seconds=30,
        )
        session.add(provider)
        session.flush()
    return provider


def _model(session, provider: Provider, name: str) -> Model:
    model = session.scalar(
        select(Model).where(Model.provider_id == provider.id, Model.model_name == name)
    )
    if model is None:
        model = Model(
            provider_id=provider.id,
            model_name=name,
            display_name=name,
            input_price=Decimal("0.5"),
            output_price=Decimal("1.5"),
            context_window=8192,
            max_output_tokens=1024,
            supports_streaming=True,
            capabilities=["chat", "streaming"],
            is_active=True,
        )
        session.add(model)
        session.flush()
    return model


def _routing_rule(session, tenant: Tenant, model: Model, provider: Provider) -> None:
    rule = session.scalar(
        select(RoutingRule).where(
            RoutingRule.tenant_id == tenant.id,
            RoutingRule.model_id == model.id,
            RoutingRule.provider_id == provider.id,
        )
    )
    if rule is None:
        session.add(
            RoutingRule(
                tenant_id=tenant.id,
                model_id=model.id,
                provider_id=provider.id,
                routing_strategy=RoutingStrategy.PRIORITY,
                priority=10,
                is_active=True,
            )
        )


def _api_key(session, tenant: Tenant, user: User) -> ApiKey:
    existing = session.scalar(
        select(ApiKey).where(ApiKey.tenant_id == tenant.id, ApiKey.name == "dev-seed-key")
    )
    if existing is not None:
        return existing
    material = generate_api_key()
    key = ApiKey(
        tenant_id=tenant.id,
        user_id=user.id,
        name="dev-seed-key",
        key_prefix=material.prefix,
        key_hash=material.key_hash,
        scopes=["models:read", "gateway:invoke"],
        is_active=True,
    )
    session.add(key)
    session.flush()
    KEY_FILE.write_text(
        json.dumps({"api_key": material.plaintext, "note": "local dev seed key"}, indent=2),
        encoding="utf-8",
    )
    return key


def _sample_requests(session, tenant: Tenant, user: User, key: ApiKey, model: Model, provider: Provider) -> None:
    for index, (reserve, charge, in_tok, out_tok) in enumerate(
        [(Decimal("20"), Decimal("5"), 120, 80), (Decimal("10"), Decimal("10"), 60, 40)], start=1
    ):
        request_id = f"seed-req-{index}"
        if session.scalar(select(ApiRequest).where(ApiRequest.request_id == request_id)):
            continue
        session.add(
            ApiRequest(
                tenant_id=tenant.id,
                api_key_id=key.id,
                user_id=user.id,
                request_id=request_id,
                requested_model=model.model_name,
                served_model=model.model_name,
                model_name=model.model_name,
                provider_name=provider.name,
                status_code=200,
                latency_ms=250,
                billing_status="reserved",
                currency="INR",
                pricing_version=1,
            )
        )
        session.flush()
        wallet_service.reserve(
            session, tenant_id=tenant.id, amount=reserve,
            gateway_request_id=request_id, api_key_id=key.id,
        )
        wallet_service.settle(
            session, tenant_id=tenant.id, gateway_request_id=request_id,
            charge=charge, pricing_version=1, commit=False,
        )
        request = session.scalar(
            select(ApiRequest).where(ApiRequest.request_id == request_id)
        )
        request.billing_status = "completed"
        request.developer_charge = charge
        session.add(
            UsageRecord(
                tenant_id=tenant.id,
                api_key_id=key.id,
                provider_id=provider.id,
                model_id=model.id,
                provider_name=provider.name,
                model_name=model.model_name,
                request_id=request_id,
                input_tokens=in_tok,
                output_tokens=out_tok,
                total_tokens=in_tok + out_tok,
                input_cost=Decimal("0.06"),
                output_cost=Decimal("0.12"),
                total_cost=Decimal("0.18"),
                currency="INR",
                pricing_version=1,
            )
        )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--yes", action="store_true", help="skip the interactive confirmation")
    args = parser.parse_args()

    if settings.app_env.strip().lower() == "production":
        print("Refusing to seed: APP_ENV=production.")
        return 2
    if not args.yes:
        answer = input(
            f"This writes demo data to the configured database (app_env={settings.app_env}). "
            "Type SEED to continue: "
        )
        if answer.strip() != "SEED":
            print("Aborted.")
            return 1

    with session_scope() as session:
        tenant = _tenant(session)
        admin = _user(session, tenant, "admin@example.com", UserRole.SUPER_ADMIN)
        developer = _user(session, tenant, "dev@example.com", UserRole.DEVELOPER)
        wallet_service.ensure_wallet(session, tenant.id, commit=False)
        wallet_service.credit(
            session, tenant_id=tenant.id, amount=Decimal("5000"),
            reason="Development seed funds", operation_id="seed:demo:credit:5000",
            actor="seed_dev_data.py", commit=False,
        )
        primary = _provider(session, "mock-primary", 10)
        secondary = _provider(session, "mock-secondary", 20)
        model = _model(session, primary, "mock-chat-model")
        model_secondary = _model(session, secondary, "mock-chat-model")
        _routing_rule(session, tenant, model, primary)
        _routing_rule(session, tenant, model_secondary, secondary)
        for seeded_model in (model, model_secondary):
            pricing_service.configure_model_price(
                session,
                model_id=seeded_model.id,
                input_price_per_million=Decimal("5"),
                output_price_per_million=Decimal("15"),
                currency="INR",
                provider_input_cost_per_million=Decimal("1"),
                provider_output_cost_per_million=Decimal("3"),
            )
        key = _api_key(session, tenant, developer)
        _sample_requests(session, tenant, developer, key, model, primary)

        wallet = wallet_service.get_wallet(session, tenant.id)

    print("Seed complete:")
    print(f"  tenant: demo (admin: {admin.email}, developer: {developer.email})")
    print(f"  password for both users: {DEV_PASSWORD} (local development only)")
    print(f"  wallet balance: {wallet.balance} {wallet.currency}")
    print("  providers: mock-primary, mock-secondary (mock type; no paid calls)")
    print(f"  dev API key file: {KEY_FILE} (gitignored; prefix only shown here)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
