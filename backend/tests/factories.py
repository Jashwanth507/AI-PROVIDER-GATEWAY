"""Factories for building valid model graphs in database tests."""

import uuid
from decimal import Decimal

from sqlalchemy.orm import Session

from app.models import (
    ApiKey,
    ApiRequest,
    Model,
    Provider,
    RoutingRule,
    Tenant,
    Transaction,
    TransactionStatus,
    TransactionType,
    UsageRecord,
    User,
    UserRole,
    Wallet,
)
from app.models.enums import (
    ProviderStatus,
    RoutingStrategy,
    TenantStatus,
    UserStatus,
    WalletStatus,
)
from app.security.api_keys import generate_api_key


def _suffix() -> str:
    return uuid.uuid4().hex[:8]


def create_tenant(
    session: Session, *, name: str = "Acme", slug: str | None = None
) -> Tenant:
    tenant = Tenant(
        name=name,
        slug=slug or f"acme-{_suffix()}",
        status=TenantStatus.ACTIVE,
    )
    session.add(tenant)
    session.flush()
    return tenant


def create_user(
    session: Session,
    tenant: Tenant,
    *,
    email: str | None = None,
    role: UserRole = UserRole.DEVELOPER,
    status: UserStatus = UserStatus.ACTIVE,
) -> User:
    user = User(
        tenant_id=tenant.id,
        email=email or f"user-{_suffix()}@example.com",
        full_name="Test User",
        role=role,
        status=status,
    )
    session.add(user)
    session.flush()
    return user


def create_api_key(
    session: Session,
    tenant: Tenant,
    *,
    key_hash: str | None = None,
    key_prefix: str | None = None,
    name: str = "Default key",
) -> ApiKey:
    material = generate_api_key()
    api_key = ApiKey(
        tenant_id=tenant.id,
        name=name,
        key_prefix=key_prefix or material.prefix,
        key_hash=key_hash or material.key_hash,
        is_active=True,
    )
    session.add(api_key)
    session.flush()
    return api_key


def create_provider(
    session: Session,
    *,
    name: str | None = None,
    provider_type: str = "mock",
    priority: int = 100,
    timeout_seconds: int = 30,
) -> Provider:
    provider = Provider(
        name=name or f"provider-{_suffix()}",
        provider_type=provider_type,
        base_url="https://example.invalid",
        status=ProviderStatus.ACTIVE,
        priority=priority,
        timeout_seconds=timeout_seconds,
    )
    session.add(provider)
    session.flush()
    return provider


def create_model(
    session: Session,
    provider: Provider,
    *,
    model_name: str | None = None,
    input_price: Decimal = Decimal("0.5"),
    output_price: Decimal = Decimal("1.5"),
    context_window: int = 8192,
) -> Model:
    model = Model(
        provider_id=provider.id,
        model_name=model_name or f"model-{_suffix()}",
        display_name="Test Model",
        input_price=input_price,
        output_price=output_price,
        context_window=context_window,
        supports_streaming=True,
        is_active=True,
    )
    session.add(model)
    session.flush()
    return model


def create_routing_rule(
    session: Session,
    tenant: Tenant,
    model: Model,
    provider: Provider,
    *,
    strategy: RoutingStrategy = RoutingStrategy.PRIORITY,
    priority: int = 100,
) -> RoutingRule:
    rule = RoutingRule(
        tenant_id=tenant.id,
        model_id=model.id,
        provider_id=provider.id,
        routing_strategy=strategy,
        priority=priority,
        is_active=True,
    )
    session.add(rule)
    session.flush()
    return rule


def create_wallet(
    session: Session,
    tenant: Tenant,
    *,
    balance: Decimal = Decimal("100.00"),
    reserved: Decimal = Decimal("0"),
    currency: str = "INR",
) -> Wallet:
    wallet = Wallet(
        tenant_id=tenant.id,
        balance=balance,
        reserved_balance=reserved,
        currency=currency,
        status=WalletStatus.ACTIVE,
    )
    session.add(wallet)
    session.flush()
    return wallet


def create_transaction(
    session: Session,
    wallet: Wallet,
    *,
    amount: Decimal = Decimal("10.00"),
    balance_before: Decimal = Decimal("100.00"),
    balance_after: Decimal = Decimal("90.00"),
    transaction_type: TransactionType = TransactionType.DEBIT,
    idempotency_key: str | None = None,
) -> Transaction:
    transaction = Transaction(
        tenant_id=wallet.tenant_id,
        wallet_id=wallet.id,
        transaction_type=transaction_type,
        amount=amount,
        balance_before=balance_before,
        balance_after=balance_after,
        status=TransactionStatus.COMPLETED,
        reference_id=f"req-{_suffix()}",
        idempotency_key=idempotency_key or f"idem-{_suffix()}",
        description="Test transaction",
    )
    session.add(transaction)
    session.flush()
    return transaction


def create_usage_record(
    session: Session,
    tenant: Tenant,
    api_key: ApiKey,
    model: Model,
    *,
    input_tokens: int = 10,
    output_tokens: int = 5,
    total_tokens: int | None = None,
    input_cost: Decimal = Decimal("0.10"),
    output_cost: Decimal = Decimal("0.20"),
) -> UsageRecord:
    record = UsageRecord(
        tenant_id=tenant.id,
        api_key_id=api_key.id,
        provider_id=model.provider_id,
        model_id=model.id,
        request_id=f"req-{_suffix()}",
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=(
            total_tokens if total_tokens is not None else input_tokens + output_tokens
        ),
        input_cost=input_cost,
        output_cost=output_cost,
        total_cost=input_cost + output_cost,
    )
    session.add(record)
    session.flush()
    return record


def create_api_request(
    session: Session,
    tenant: Tenant,
    api_key: ApiKey,
    *,
    status_code: int = 200,
    latency_ms: int = 42,
) -> ApiRequest:
    api_request = ApiRequest(
        tenant_id=tenant.id,
        api_key_id=api_key.id,
        request_id=f"req-{_suffix()}",
        model_name="test-model",
        provider_name="test-provider",
        status_code=status_code,
        latency_ms=latency_ms,
    )
    session.add(api_request)
    session.flush()
    return api_request
