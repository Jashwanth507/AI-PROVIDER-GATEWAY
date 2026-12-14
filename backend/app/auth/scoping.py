"""Reusable tenant-scoping for database queries.

The backend connects with a BYPASSRLS role, so RLS cannot be relied on for
isolation. Every query touching tenant-owned data must go through this helper
(or an equivalent explicit tenant filter) using the tenant id from an
authenticated context.
"""

import uuid

from sqlalchemy import Select


def tenant_scoped(statement: Select, tenant_column, tenant_id: uuid.UUID) -> Select:
    """Add ``tenant_column = tenant_id`` to a SELECT statement."""
    return statement.where(tenant_column == tenant_id)
