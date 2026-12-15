import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.db.health import check_database_connection

EXPECTED_TABLES = {
    "tenants",
    "users",
    "api_keys",
    "providers",
    "models",
    "routing_rules",
    "wallets",
    "transactions",
    "usage_records",
    "api_requests",
}


def test_database_connection_executes_select_one(db_session: Session) -> None:
    assert db_session.execute(text("SELECT 1")).scalar_one() == 1


def test_all_expected_tables_exist(db_engine: Engine) -> None:
    tables = set(inspect(db_engine).get_table_names())
    assert EXPECTED_TABLES <= tables


def test_check_database_connection_with_engine(db_engine: Engine) -> None:
    assert check_database_connection(db_engine) is True


def test_check_database_connection_without_configuration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _raise_not_configured() -> None:
        raise RuntimeError("database not configured")

    monkeypatch.setattr("app.db.health.get_engine", _raise_not_configured)

    assert check_database_connection() is False


def test_db_health_endpoint_ok(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "app.api.routes.health.check_database_connection", lambda: True
    )

    response = client.get("/health/db")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "reachable"}


def test_db_health_endpoint_unavailable(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "app.api.routes.health.check_database_connection", lambda: False
    )

    response = client.get("/health/db")

    assert response.status_code == 503
    assert response.json() == {"status": "unavailable", "database": "unreachable"}

def test_database_url_env_override(monkeypatch) -> None:
    """A full DATABASE_URL (hosting platforms) takes precedence over DB_*."""
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql+psycopg://user:pass@pooler.example.com:6543/postgres?sslmode=require",
    )
    from app.core.config import settings

    url = settings.database_url
    assert url is not None
    assert url.host == "pooler.example.com"
    assert url.port == 6543
    assert url.query.get("sslmode") == "require"
