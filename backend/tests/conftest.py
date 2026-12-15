from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401  (registers every model on Base.metadata)
from app.core.config import settings
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.routing.dependencies import get_circuit_breaker_registry

TEST_JWT_SECRET = "test-jwt-secret-not-for-production"


@pytest.fixture(autouse=True)
def _reset_circuit_breakers() -> Iterator[None]:
    """Circuit breakers are process-wide; isolate them per test."""
    get_circuit_breaker_registry.cache_clear()
    yield
    get_circuit_breaker_registry.cache_clear()


@pytest.fixture(autouse=True)
def _disable_rate_limiting(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Rate limiting is exercised in dedicated tests; keep the rest of the
    suite (hundreds of same-IP testclient calls) unthrottled."""
    from app.core.rate_limit import limiter

    monkeypatch.setattr(settings, "rate_limit_enabled", False)
    limiter.clear()
    yield
    limiter.clear()


@pytest.fixture(autouse=True)
def _fake_provider_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    """Provider adapters need an API key to be considered eligible.

    CI runners have no backend/.env, so tests must not depend on a
    developer's real provider keys. Tests that verify unconfigured
    behavior override these values with monkeypatch themselves.
    """
    monkeypatch.setattr(settings, "tb_api_key", SecretStr("test-tb-key-not-real"))
    monkeypatch.setattr(
        settings, "gemini_api_key", SecretStr("test-gemini-key-not-real")
    )


@pytest.fixture()
def client(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    """Test client wired to the isolated database fixture."""
    monkeypatch.setattr(settings, "jwt_secret", SecretStr(TEST_JWT_SECRET))

    def _override_get_db() -> Iterator[Session]:
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    try:
        with TestClient(app) as test_client:
            # Expose the isolated session to test helpers that need to fund
            # wallets or inspect billing rows.
            test_client.db_session = db_session  # type: ignore[attr-defined]
            yield test_client
    finally:
        app.dependency_overrides.clear()


@pytest.fixture()
def db_engine() -> Iterator[Engine]:
    """Isolated in-memory SQLite database with foreign keys enforced.

    StaticPool keeps a single connection so the in-memory schema survives
    across sessions. This is an isolated unit-test database: it never touches
    Supabase or any production data.
    """
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)
    try:
        yield engine
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


@pytest.fixture()
def db_session(db_engine: Engine) -> Iterator[Session]:
    """Session bound to the isolated test database."""
    with Session(db_engine, expire_on_commit=False) as session:
        yield session
        session.rollback()
