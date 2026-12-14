"""Helpers for exercising the auth API in tests."""

from fastapi.testclient import TestClient

DEFAULT_PASSWORD = "CorrectHorse123"


def register(
    client: TestClient,
    *,
    email: str = "owner@example.com",
    password: str = DEFAULT_PASSWORD,
    tenant_name: str = "Acme Corp",
    name: str = "Owner",
):
    return client.post(
        "/auth/register",
        json={
            "name": name,
            "email": email,
            "password": password,
            "tenant_name": tenant_name,
        },
    )


def login(
    client: TestClient,
    *,
    email: str = "owner@example.com",
    password: str = DEFAULT_PASSWORD,
) -> str:
    response = client.post(
        "/auth/login", json={"email": email, "password": password}
    )
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


def auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}
