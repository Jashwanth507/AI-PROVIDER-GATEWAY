"""Drift guard: every tenant-owned table must have an RLS policy entry.

`sql/rls_policies.sql` is applied deliberately (not by Alembic), so this
test keeps it in sync with the models as new tenant-owned tables appear.
It does not execute any SQL.
"""

from pathlib import Path

import app.models  # noqa: F401  (registers every model on Base.metadata)
from app.db.base import Base

RLS_FILE = Path(__file__).resolve().parents[1] / "sql" / "rls_policies.sql"


def _policy_text() -> str:
    return RLS_FILE.read_text(encoding="utf-8")


def test_every_tenant_owned_table_has_rls_policy() -> None:
    text = _policy_text()
    missing = []
    for table in Base.metadata.tables.values():
        if "tenant_id" in table.columns:
            if f"ON {table.name}" not in text:
                missing.append(table.name)
    assert not missing, f"tenant-owned tables without RLS policy: {missing}"


def test_tenants_table_has_rls_policy() -> None:
    # The tenants table is scoped by its own id, not a tenant_id column.
    assert "ON tenants" in _policy_text()


def test_platform_internal_tables_are_documented_as_excluded() -> None:
    text = _policy_text()
    for table in ("payment_webhook_events", "model_prices"):
        assert f"ON {table}" not in text
        assert table in text  # listed in the deliberate-exclusion comment
