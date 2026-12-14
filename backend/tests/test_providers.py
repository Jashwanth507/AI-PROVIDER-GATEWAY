"""Provider interface, registry, mock adapters and registry-selection tests."""

from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import select

from app.core.config import settings
from app.main import app
from app.providers import (
    AnthropicProvider,
    BaseProvider,
    DuplicateProviderError,
    GeminiProvider,
    OpenAIProvider,
    ProviderChoice,
    ProviderKind,
    ProviderMessage,
    ProviderMessageOut,
    ProviderNotConfigured,
    ProviderRegistry,
    ProviderRequest,
    ProviderResponse,
    ProviderUsage,
    TopBillingProvider,
    UnknownProviderError,
)
from app.providers.dependencies import get_provider_registry
from app.providers.mock_provider import MockProvider
from app.models import Tenant
from app.services import wallet as wallet_service
from app.services.pricing import configure_model_price
from tests.auth_helpers import auth_header, login, register
from tests.factories import create_model, create_provider

pytestmark = pytest.mark.anyio


@pytest.fixture()
def anyio_backend() -> str:
    return "asyncio"


def test_adapters_implement_common_interface() -> None:
    assert issubclass(TopBillingProvider, BaseProvider)
    assert issubclass(GeminiProvider, BaseProvider)
    assert TopBillingProvider.provider_kind == ProviderKind.LIVE

    for adapter in (
        GeminiProvider(api_key=""),
        OpenAIProvider(),
        AnthropicProvider(),
    ):
        assert isinstance(adapter, BaseProvider)
        assert adapter.provider_name
        assert adapter.provider_kind in {ProviderKind.LIVE, ProviderKind.MOCK}
        assert hasattr(adapter, "generate")


def test_shared_request_and_response_validation() -> None:
    with pytest.raises(ValidationError):
        ProviderMessage(role="robot", content="hi")
    with pytest.raises(ValidationError):
        ProviderMessage(role="user", content="")

    with pytest.raises(ValidationError):
        ProviderResponse(
            id="x", model="m", choices=[], provider="p"
        )


def test_registry_registration_and_retrieval() -> None:
    provider = OpenAIProvider()
    registry = ProviderRegistry([provider])

    assert registry.get("openai") is provider
    assert registry.is_registered("openai")
    assert registry.names() == ("openai",)


def test_registry_rejects_unknown_provider() -> None:
    with pytest.raises(UnknownProviderError):
        ProviderRegistry().get("nope")


def test_registry_rejects_duplicate_registration() -> None:
    registry = ProviderRegistry([OpenAIProvider()])

    with pytest.raises(DuplicateProviderError):
        registry.register(OpenAIProvider())


def test_registry_allows_replacement_for_tests() -> None:
    registry = ProviderRegistry([OpenAIProvider()])
    replacement = OpenAIProvider()

    registry.register(replacement, replace=True)

    assert registry.get("openai") is replacement


def test_registry_reports_unconfigured_provider() -> None:
    registry = ProviderRegistry([GeminiProvider(api_key="")])

    assert registry.is_configured("gemini") is False
    assert "gemini" not in registry.available()
    assert registry.describe()["gemini"]["kind"] == "live"
    assert registry.describe()["gemini"]["configured"] is False


class DemoMockProvider(MockProvider):
    provider_name = "demo_mock"
    mock_label = "demo_mock"


async def test_mock_provider_is_identifiable() -> None:
    provider = DemoMockProvider()

    result = await provider.generate(
        ProviderRequest(
            model="mock-model",
            messages=[ProviderMessage(role="user", content="hello")],
        )
    )

    assert provider.provider_kind == ProviderKind.MOCK
    assert result.provider == "demo_mock"
    assert result.metadata["mock"] == "true"
    assert result.choices[0].message.content.startswith("[MOCK demo_mock]")
    assert result.usage is None


async def test_mocks_are_disabled_in_production(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "app_env", "production")
    provider = DemoMockProvider()

    assert provider.is_configured() is False
    with pytest.raises(ProviderNotConfigured):
        await provider.generate(
            ProviderRequest(
                model="mock-model",
                messages=[ProviderMessage(role="user", content="hello")],
            )
        )


class StubProvider(BaseProvider):
    provider_name = "stub"
    provider_kind = ProviderKind.LIVE

    async def generate(self, request: ProviderRequest) -> ProviderResponse:
        return ProviderResponse(
            id="stub-1",
            model="stub-served-model",
            choices=[
                ProviderChoice(
                    message=ProviderMessageOut(
                        role="assistant", content="stub reply"
                    ),
                    finish_reason="stop",
                )
            ],
            usage=ProviderUsage(
                input_tokens=3, output_tokens=2, total_tokens=5
            ),
            provider="stub",
            upstream_request_id="stub-req-1",
            finish_reason="stop",
        )


def test_unified_api_selects_provider_from_registry(
    client: TestClient,
    db_session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "default_provider", "stub")
    app.dependency_overrides[get_provider_registry] = lambda: ProviderRegistry(
        [StubProvider()]
    )

    provider = create_provider(
        db_session, name="Stub Provider", provider_type="stub"
    )
    model = create_model(db_session, provider, model_name="any-model")
    db_session.commit()
    configure_model_price(
        db_session,
        model_id=model.id,
        input_price_per_million=Decimal("10"),
        output_price_per_million=Decimal("20"),
    )

    assert register(client).status_code == 201
    tenant = db_session.scalar(select(Tenant))
    wallet_service.credit(
        db_session,
        tenant_id=tenant.id,
        amount=Decimal("100"),
        reason="test funding",
        operation_id=f"fund-{tenant.id}",
    )
    token = login(client)
    key_response = client.post(
        "/api-keys",
        json={"name": "k", "scopes": ["gateway:invoke"]},
        headers=auth_header(token),
    )
    assert key_response.status_code == 201
    api_key = key_response.json()["api_key"]

    response = client.post(
        "/v1/chat/completions",
        json={
            "model": "any-model",
            "messages": [{"role": "user", "content": "hi"}],
        },
        headers={"Authorization": f"Bearer {api_key}"},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["model"] == "stub-served-model"
    assert body["choices"][0]["message"]["content"] == "stub reply"
    assert body["usage"] == {
        "prompt_tokens": 3,
        "completion_tokens": 2,
        "total_tokens": 5,
    }
