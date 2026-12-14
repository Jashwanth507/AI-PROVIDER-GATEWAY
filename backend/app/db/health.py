"""Database connectivity check used by readiness probes and tests."""

import logging

from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from app.db.session import get_engine

logger = logging.getLogger(__name__)


def check_database_connection(engine: Engine | None = None) -> bool:
    """Run ``SELECT 1`` and report whether the database answered.

    A failure is logged and reported as ``False``; it is never swallowed
    silently. Credentials are not logged.
    """
    try:
        active_engine = engine if engine is not None else get_engine()
        with active_engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except RuntimeError:
        logger.warning("Database connectivity check skipped: database is not configured")
        return False
    except SQLAlchemyError as exc:
        logger.error("Database connectivity check failed (%s)", type(exc).__name__)
        logger.debug("Database connectivity failure detail", exc_info=True)
        return False

    return True
