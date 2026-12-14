"""Read-only integration tests against a real PostgreSQL database.

These are opt-in and skipped unless TEST_DATABASE_URL is set. Point it at a
disposable or dedicated test database, never at production data. The tests
only run SELECT 1 and inspect table names; they never write or drop anything.
"""

import os

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.pool import NullPool

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not TEST_DATABASE_URL,
        reason="TEST_DATABASE_URL is not set (integration tests are opt-in)",
    ),
]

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


def test_select_one_against_postgres() -> None:
    assert TEST_DATABASE_URL is not None
    engine = create_engine(TEST_DATABASE_URL, poolclass=NullPool)
    try:
        with engine.connect() as connection:
            assert connection.execute(text("SELECT 1")).scalar_one() == 1
    finally:
        engine.dispose()


def test_expected_tables_exist_after_migration() -> None:
    assert TEST_DATABASE_URL is not None
    engine = create_engine(TEST_DATABASE_URL, poolclass=NullPool)
    try:
        tables = set(inspect(engine).get_table_names())
    finally:
        engine.dispose()

    assert EXPECTED_TABLES <= tables
