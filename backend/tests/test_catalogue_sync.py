"""Catalogue synchronization tests (isolated SQLite, no live providers)."""

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.integrations.top_billing.client import TopBillingClient
from app.models import Model, Provider, ProviderStatus
from app.providers.errors import ProviderTimeoutError
from app.providers.gemini import GeminiModelInfo
from app.services.catalogue import (
    list_public_catalogue,
    sync_gemini_catalogue,
    sync_mock_catalogue,
    sync_top_billing_catalogue,
)

pytestmark = pytest.mark.anyio


@pytest.fixture()
def anyio_backend() -> str:
    return "asyncio"


def _models_response() -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "object": "list",
            "data": [
                {
                    "id": "tb-model-a",
                    "object": "model",
                    "display_name": "Model A",
                    "context_window": 128000,
                    "max_output_tokens": 8192,
                    "capabilities": ["chat", "streaming"],
                    "owned_by": "topbilling",
                },
                {
                    "id": "tb-model-b",
                    "object": "model",
                    "display_name": "Model B",
                    "capabilities": ["chat"],
                },
            ],
            "has_more": False,
        },
        headers={"x-request-id": "tb_req_catalogue"},
    )


def _top_billing_client(handler=None) -> TopBillingClient:
    return TopBillingClient(
        api_key="tb_test_key_not_real",
        base_url="https://api.topbilling.in/v1",
        transport=httpx.MockTransport(handler or (lambda request: _models_response())),
    )


class GeminiStub:
    def __init__(self, *, configured: bool = True, models=None, error=None):
        self._configured = configured
        self._models = models or []
        self._error = error

    def is_configured(self) -> bool:
        return self._configured

    async def list_models(self):
        if self._error is not None:
            raise self._error
        return self._models


async def test_top_billing_sync_upserts_without_duplicates(
    db_session: Session,
) -> None:
    client = _top_billing_client()
    try:
        first = await sync_top_billing_catalogue(db_session, client)
        second = await sync_top_billing_catalogue(db_session, client)
    finally:
        await client.aclose()

    assert first.status == "synced"
    assert (first.models_seen, first.created, first.updated) == (2, 2, 0)
    assert (second.created, second.updated) == (0, 2)
    assert db_session.scalar(select(func.count()).select_from(Model)) == 2

    model = db_session.scalar(select(Model).where(Model.model_name == "tb-model-a"))
    assert model.display_name == "Model A"
    assert model.context_window == 128000
    assert model.max_output_tokens == 8192
    assert model.capabilities == ["chat", "streaming"]
    assert model.supports_streaming is True
    assert model.input_price is None
    assert model.output_price is None
    assert model.is_active is True


async def test_top_billing_sync_failure_rolls_back(db_session: Session) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    client = _top_billing_client(handler)
    try:
        report = await sync_top_billing_catalogue(db_session, client)
    finally:
        await client.aclose()

    assert report.status == "error"
    assert db_session.scalar(select(func.count()).select_from(Provider)) == 0


async def test_gemini_sync_registers_inactive_models(db_session: Session) -> None:
    gemini = GeminiStub(
        models=[
            GeminiModelInfo(
                name="models/gemini-test-1",
                displayName="Gemini Test 1",
                description="test model",
                inputTokenLimit=1000,
                outputTokenLimit=100,
                supportedGenerationMethods=["generateContent"],
            )
        ]
    )

    report = await sync_gemini_catalogue(db_session, gemini)

    assert report.status == "synced"
    assert report.created == 1
    model = db_session.scalar(select(Model))
    assert model.model_name == "gemini-test-1"
    assert model.display_name == "Gemini Test 1"
    assert model.context_window == 1000
    assert model.max_output_tokens == 100
    # Created inactive until an administrator activates the model; streaming
    # support is derived from the advertised generateContent method.
    assert model.is_active is False
    assert model.supports_streaming is True


async def test_gemini_sync_skips_without_credentials(db_session: Session) -> None:
    report = await sync_gemini_catalogue(
        db_session, GeminiStub(configured=False)
    )

    assert report.status == "skipped"
    assert db_session.scalar(select(func.count()).select_from(Provider)) == 0


async def test_gemini_sync_handles_provider_error(db_session: Session) -> None:
    report = await sync_gemini_catalogue(
        db_session,
        GeminiStub(error=ProviderTimeoutError("timeout", provider="gemini")),
    )

    assert report.status == "error"
    assert report.message == "ProviderTimeoutError"


def test_mock_catalogue_is_labelled_and_disabled_in_production(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    reports = sync_mock_catalogue(db_session)

    assert {report.provider for report in reports} == {"openai", "anthropic"}
    assert all(report.message and "MOCK" in report.message for report in reports)
    providers = db_session.scalars(select(Provider)).all()
    assert all(provider.is_mock for provider in providers)
    models = db_session.scalars(select(Model)).all()
    assert {model.model_name for model in models} == {
        "mock-openai-chat",
        "mock-anthropic-chat",
    }

    monkeypatch.setattr("app.services.catalogue.settings.app_env", "production")
    reports = sync_mock_catalogue(db_session)
    assert all(report.status == "skipped" for report in reports)


async def test_public_listing_filters_inactive_and_mock_models(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _top_billing_client()
    try:
        await sync_top_billing_catalogue(db_session, client)
    finally:
        await client.aclose()
    sync_mock_catalogue(db_session)

    assert len(list_public_catalogue(db_session)) == 4

    model_b = db_session.scalar(
        select(Model).where(Model.model_name == "tb-model-b")
    )
    model_b.is_active = False
    db_session.commit()

    monkeypatch.setattr("app.services.catalogue.settings.app_env", "production")
    public = list_public_catalogue(db_session)

    assert [model.model_name for model in public] == ["tb-model-a"]


async def test_top_billing_sync_preserves_admin_deactivation(
    db_session: Session,
) -> None:
    """Regression: re-sync must not reactivate admin-disabled models/providers."""
    client = _top_billing_client()
    try:
        await sync_top_billing_catalogue(db_session, client)
        model = db_session.scalar(
            select(Model).where(Model.model_name == "tb-model-a")
        )
        provider = db_session.scalar(
            select(Provider).where(Provider.provider_type == "top_billing")
        )
        model.is_active = False
        provider.status = ProviderStatus.DISABLED
        db_session.commit()

        report = await sync_top_billing_catalogue(db_session, client)
    finally:
        await client.aclose()

    assert report.status == "synced"
    db_session.refresh(model)
    db_session.refresh(provider)
    assert model.is_active is False
    assert provider.status is ProviderStatus.DISABLED
    # Metadata refresh still applies without touching admin state.
    assert model.display_name == "Model A"


async def test_gemini_sync_preserves_activation_and_derives_streaming(
    db_session: Session,
) -> None:
    """Regression: Gemini sync derives streaming support and preserves admin
    activation instead of forcing every model inactive on each sync."""
    gemini = GeminiStub(
        models=[
            GeminiModelInfo(
                name="models/gemini-test-stream",
                displayName="Gemini Stream Test",
                inputTokenLimit=1000,
                outputTokenLimit=100,
                supportedGenerationMethods=[
                    "generateContent",
                    "streamGenerateContent",
                ],
            )
        ]
    )

    first = await sync_gemini_catalogue(db_session, gemini)
    assert first.created == 1
    model = db_session.scalar(select(Model))
    assert model.is_active is False  # created inactive until admin activates
    assert model.supports_streaming is True  # derived from supported methods

    model.is_active = True
    db_session.commit()

    second = await sync_gemini_catalogue(db_session, gemini)
    assert second.status == "synced"
    db_session.refresh(model)
    assert model.is_active is True  # admin activation preserved across syncs
    assert model.supports_streaming is True


async def test_top_billing_sync_prices_new_models_from_tb_cost(
    db_session: Session,
) -> None:
    """Models get a first price = TB cost x markup; admin prices are kept."""
    from decimal import Decimal

    from app.core.config import settings
    from app.services.pricing import configure_model_price, get_active_price

    def handler(request):
        return httpx.Response(
            200,
            json={
                "object": "list",
                "data": [
                    {"id": "claude-x", "capabilities": ["chat"],
                     "pricing": {"input_per_million": 100, "output_per_million": "400.5"}},
                    {"id": "no-pricing", "capabilities": ["chat"]},
                    {"id": "half-priced", "capabilities": ["chat"],
                     "pricing": {"input_per_million": 1}},
                ],
                "has_more": False,
            },
        )

    client = _top_billing_client(handler)
    try:
        report = await sync_top_billing_catalogue(db_session, client)
        claude = db_session.scalar(select(Model).where(Model.model_name == "claude-x"))
        price = get_active_price(db_session, claude.id)
        markup = Decimal(str(settings.pricing_markup))
        assert price.input_price_per_million == Decimal(100) * markup
        assert price.output_price_per_million == (Decimal("400.5") * markup).quantize(Decimal("0.000001"))
        assert price.provider_input_cost_per_million == Decimal(100)
        assert price.currency == "INR"
        assert claude.provider_metadata["pricing"]["input_per_million"] == 100
        assert "Priced 1" in (report.message or "")
        for name in ("no-pricing", "half-priced"):
            model = db_session.scalar(select(Model).where(Model.model_name == name))
            assert get_active_price(db_session, model.id) is None

        # An admin-set price survives later syncs.
        configure_model_price(db_session, model_id=claude.id,
                              input_price_per_million=Decimal(7), output_price_per_million=Decimal(9))
        await sync_top_billing_catalogue(db_session, client)
        assert get_active_price(db_session, claude.id).input_price_per_million == Decimal(7)
    finally:
        await client.aclose()
