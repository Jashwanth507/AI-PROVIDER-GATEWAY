"""Model catalogue API tests (public listing + super-admin management)."""

import uuid

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.integrations.top_billing.client import TopBillingClient
from app.integrations.top_billing.dependency import get_top_billing_client
from app.main import app
from app.models import Model, Provider, ProviderStatus, User, UserRole
from app.providers.dependencies import get_gemini_provider
from app.providers.gemini import GeminiModelInfo
from tests.auth_helpers import auth_header, login, register
from tests.factories import create_model, create_provider


def _login(client: TestClient, *, email: str, tenant_name: str) -> str:
    assert register(client, email=email, tenant_name=tenant_name).status_code == 201
    return login(client, email=email)


def _super_admin_token(client: TestClient, db_session: Session) -> str:
    token = _login(client, email="admin@example.com", tenant_name="Admin Tenant")
    user = db_session.scalar(select(User).where(User.email == "admin@example.com"))
    user.role = UserRole.SUPER_ADMIN
    db_session.commit()
    return token


def _developer_key(client: TestClient) -> str:
    token = _login(client, email="dev@example.com", tenant_name="Dev Tenant")
    response = client.post(
        "/api-keys",
        json={"name": "k", "scopes": ["models:read", "gateway:invoke"]},
        headers=auth_header(token),
    )
    assert response.status_code == 201, response.text
    return response.json()["api_key"]


def test_public_model_list_requires_api_key(client: TestClient) -> None:
    assert client.get("/v1/models").status_code == 401


def test_public_model_list_returns_enabled_models(
    client: TestClient, db_session: Session
) -> None:
    provider = create_provider(db_session, name="Catalogue Provider")
    enabled = create_model(db_session, provider, model_name="model-enabled")
    disabled = create_model(db_session, provider, model_name="model-disabled")
    disabled.is_active = False
    db_session.commit()
    api_key = _developer_key(client)

    response = client.get(
        "/v1/models", headers={"Authorization": f"Bearer {api_key}"}
    )

    assert response.status_code == 200, response.text
    names = [item["model_name"] for item in response.json()["data"]]
    assert names == ["model-enabled"]
    assert response.json()["data"][0]["provider_name"] == "Catalogue Provider"
    assert "key_hash" not in response.text
    assert enabled.id


def test_public_model_list_hides_mocks_in_production(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    mock_provider = Provider(
        name="OpenAI (mock)",
        provider_type="openai",
        status=ProviderStatus.ACTIVE,
        is_mock=True,
    )
    db_session.add(mock_provider)
    db_session.flush()
    create_model(db_session, mock_provider, model_name="mock-openai-chat")
    db_session.commit()
    api_key = _developer_key(client)

    dev_list = client.get(
        "/v1/models", headers={"Authorization": f"Bearer {api_key}"}
    )
    assert dev_list.status_code == 200
    assert len(dev_list.json()["data"]) == 1

    monkeypatch.setattr("app.services.catalogue.settings.app_env", "production")
    prod_list = client.get(
        "/v1/models", headers={"Authorization": f"Bearer {api_key}"}
    )
    assert prod_list.status_code == 200
    assert prod_list.json()["data"] == []


def test_admin_endpoints_require_super_admin(
    client: TestClient, db_session: Session
) -> None:
    assert client.get("/admin/models").status_code == 401

    developer_token = _login(
        client, email="dev@example.com", tenant_name="Dev Tenant"
    )
    assert (
        client.get("/admin/models", headers=auth_header(developer_token)).status_code
        == 403
    )

    admin_token = _super_admin_token(client, db_session)
    assert (
        client.get("/admin/models", headers=auth_header(admin_token)).status_code
        == 200
    )


def test_admin_create_and_patch_model(
    client: TestClient, db_session: Session
) -> None:
    provider = create_provider(db_session)
    db_session.commit()
    token = _super_admin_token(client, db_session)
    headers = auth_header(token)

    payload = {
        "provider_id": str(provider.id),
        "model_name": "admin-model",
        "display_name": "Admin Model",
        "capabilities": ["chat"],
        "context_window": 4096,
        "max_output_tokens": 512,
        "input_price": "0.5",
        "output_price": "1.25",
        "supports_streaming": False,
        "is_active": True,
    }

    created = client.post("/admin/models", json=payload, headers=headers)
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["model_name"] == "admin-model"
    assert body["input_price"] == "0.5"
    assert body["output_price"] == "1.25"

    duplicate = client.post("/admin/models", json=payload, headers=headers)
    assert duplicate.status_code == 409

    unknown_provider = client.post(
        "/admin/models",
        json={**payload, "provider_id": str(uuid.uuid4()), "model_name": "other"},
        headers=headers,
    )
    assert unknown_provider.status_code == 404

    patched = client.patch(
        f"/admin/models/{body['id']}",
        json={"is_active": False, "input_price": "1.5"},
        headers=headers,
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["is_active"] is False
    assert patched.json()["input_price"] == "1.5"

    assert (
        client.patch(
            f"/admin/models/{uuid.uuid4()}",
            json={"is_active": True},
            headers=headers,
        ).status_code
        == 404
    )


class _GeminiStub:
    def is_configured(self) -> bool:
        return True

    async def list_models(self):
        return [
            GeminiModelInfo(
                name="models/gemini-test-1",
                displayName="Gemini Test 1",
                inputTokenLimit=1000,
                outputTokenLimit=100,
                supportedGenerationMethods=["generateContent"],
            )
        ]


def test_admin_provider_sync(
    client: TestClient, db_session: Session
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "object": "list",
                "data": [
                    {
                        "id": "tb-sync-model",
                        "display_name": "TB Sync Model",
                        "capabilities": ["chat"],
                    }
                ],
                "has_more": False,
            },
            headers={"x-request-id": "tb_req_sync"},
        )

    tb_client = TopBillingClient(
        api_key="tb_test_key_not_real",
        base_url="https://api.topbilling.in/v1",
        transport=httpx.MockTransport(handler),
    )
    app.dependency_overrides[get_top_billing_client] = lambda: tb_client
    app.dependency_overrides[get_gemini_provider] = lambda: _GeminiStub()

    token = _super_admin_token(client, db_session)

    first = client.post("/admin/providers/sync", headers=auth_header(token))
    assert first.status_code == 200, first.text
    providers = {report["provider"]: report for report in first.json()["results"]}
    assert providers["top_billing"]["status"] == "synced"
    assert providers["gemini"]["status"] == "synced"
    assert providers["openai"]["message"].startswith("MOCK")

    provider_count = len(db_session.scalars(select(Provider)).all())
    model_count = len(db_session.scalars(select(Model)).all())
    assert provider_count == 4
    assert model_count == 4  # 1 Top Billing + 1 Gemini + 2 mock

    second = client.post("/admin/providers/sync", headers=auth_header(token))
    assert second.status_code == 200, second.text
    assert len(db_session.scalars(select(Provider)).all()) == provider_count
    assert len(db_session.scalars(select(Model)).all()) == model_count

    providers_response = client.get(
        "/admin/providers", headers=auth_header(token)
    )
    assert providers_response.status_code == 200
    names = {item["name"] for item in providers_response.json()}
    assert "Top Billing" in names
    assert all(item["last_synced_at"] for item in providers_response.json())


def test_admin_create_model_with_modalities_and_timestamps(
    client: TestClient, db_session: Session
) -> None:
    provider = create_provider(db_session)
    db_session.commit()
    token = _super_admin_token(client, db_session)
    headers = auth_header(token)

    created = client.post(
        "/admin/models",
        json={
            "provider_id": str(provider.id),
            "model_name": "vendor-model-x",
            "public_model_id": "public-alias-x",
            "display_name": "Vendor Model X",
            "capabilities": ["chat"],
            "input_modalities": ["text", "image"],
            "output_modalities": ["text"],
            "context_window": 32768,
            "supports_streaming": True,
            "is_active": True,
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["public_model_id"] == "public-alias-x"
    assert body["input_modalities"] == ["text", "image"]
    assert body["output_modalities"] == ["text"]
    assert body["created_at"] is not None
    assert body["updated_at"] is not None

    patched = client.patch(
        f"/admin/models/{body['id']}",
        json={"input_modalities": ["text"]},
        headers=headers,
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["input_modalities"] == ["text"]
    assert patched.json()["output_modalities"] == ["text"]
