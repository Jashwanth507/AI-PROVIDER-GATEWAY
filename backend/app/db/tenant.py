"""Tenant context helpers.

Application-level authorization is the primary isolation mechanism: every
tenant-owned query must filter by ``tenant_id``. As defense in depth,
``set_tenant_context`` exposes the tenant to PostgreSQL so the RLS policies in
``sql/rls_policies.sql`` can enforce the same rule inside the database.
"""

import uuid

from sqlalchemy import text
from sqlalchemy.orm import Session


def set_tenant_context(session: Session, tenant_id: uuid.UUID) -> None:
    """Set ``app.tenant_id`` for the current transaction.

    ``set_config(..., is_local=True)`` scopes the value to the transaction, so
    it cannot leak to another request that reuses the pooled connection. It is
    a no-op on non-PostgreSQL backends (e.g. SQLite in tests).
    """
    if session.get_bind().dialect.name != "postgresql":
        return

    session.execute(
        text("SELECT set_config('app.tenant_id', :tenant_id, true)"),
        {"tenant_id": str(tenant_id)},
    )
