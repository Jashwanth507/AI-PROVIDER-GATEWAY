"""Database engine and session management.

The engine is created lazily so the application can start (and tests can run)
without a configured database. Once the Supabase credentials are set,
``get_db`` provides a SQLAlchemy session per request.
"""

import logging
from collections.abc import Generator
from contextlib import contextmanager

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings

logger = logging.getLogger(__name__)

_engine: Engine | None = None
_session_factory: sessionmaker | None = None


def _engine_options() -> dict:
    """Connection pool options for PostgreSQL.

    ``prepare_threshold=None`` disables psycopg server-side prepared
    statements. (``0`` does the opposite: it prepares *every* query on first
    use.) Behind Supabase's transaction-mode pooler a prepared
    statement may land on a different server connection than the one that
    prepared it, which fails. The app keeps no session-level state
    (no advisory locks, temp tables, or SET SESSION usage in app code),
    so transaction pooling is compatible.
    """
    return {
        "pool_pre_ping": True,
        "echo": settings.db_echo,
        "pool_size": settings.db_pool_size,
        "max_overflow": settings.db_max_overflow,
        "pool_timeout": settings.db_pool_timeout,
        "pool_recycle": settings.db_pool_recycle,
        "connect_args": {"prepare_threshold": None},
    }


def get_engine() -> Engine:
    """Return the shared engine, creating it on first use."""
    global _engine

    if _engine is None:
        database_url = settings.database_url
        if database_url is None:
            raise RuntimeError(
                "Database is not configured. Set DB_HOST, DB_USER and "
                "DB_PASSWORD in backend/.env."
            )

        _engine = create_engine(database_url, **_engine_options())
        logger.info("Database engine created")

    return _engine


def get_session_factory() -> sessionmaker:
    """Return the shared session factory, creating it on first use."""
    global _session_factory

    if _session_factory is None:
        _session_factory = sessionmaker(
            bind=get_engine(),
            autoflush=False,
            expire_on_commit=False,
        )

    return _session_factory


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency that yields a database session per request."""
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()


@contextmanager
def session_scope() -> Generator[Session, None, None]:
    """Transactional session for scripts, background work and tests."""
    session = get_session_factory()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def dispose_engine() -> None:
    """Dispose of the engine and session factory (used on shutdown)."""
    global _engine, _session_factory

    if _engine is not None:
        _engine.dispose()
    _engine = None
    _session_factory = None
