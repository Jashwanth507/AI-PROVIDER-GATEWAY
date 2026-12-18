"""Unhandled exceptions must still return CORS headers.

Regression: a bare exception in a route was rendered by Starlette's
ServerErrorMiddleware *outside* CORSMiddleware, so the browser received a 500
without Access-Control-Allow-Origin, hid it, and the frontend could only show
"Failed to fetch" / "Could not reach the API".
"""

from collections.abc import Iterator

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import create_app

ORIGIN = "https://frontend.example.test"


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setattr(settings, "cors_origins", ORIGIN)
    app = create_app()
    router = APIRouter()

    @router.get("/__boom")
    def boom() -> dict:
        raise RuntimeError("secret internal detail")

    app.include_router(router)
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


def test_unhandled_exception_returns_json_500_with_cors(client: TestClient) -> None:
    response = client.get("/__boom", headers={"Origin": ORIGIN})

    assert response.status_code == 500
    assert response.headers.get("access-control-allow-origin") == ORIGIN
    assert response.headers.get("access-control-allow-credentials") == "true"
    body = response.json()
    assert body["error"]["code"] == "internal_error"
    assert body["request_id"].startswith("gw_")
    assert response.headers["x-gateway-request-id"] == body["request_id"]


def test_unhandled_exception_does_not_leak_details(client: TestClient) -> None:
    response = client.get("/__boom", headers={"Origin": ORIGIN})

    assert "secret internal detail" not in response.text
    assert "Traceback" not in response.text


def test_unhandled_exception_rejects_foreign_origin(client: TestClient) -> None:
    response = client.get("/__boom", headers={"Origin": "https://evil.example"})

    assert response.status_code == 500
    assert "access-control-allow-origin" not in response.headers
