"""harden client role privileges on public tables

Removes TRUNCATE/REFERENCES/TRIGGER/MAINTAIN from the Supabase client roles
(anon, authenticated, service_role) on every public application table and from
the schema-specific default privileges for future tables created by postgres.

TRUNCATE in particular is not subject to Row Level Security, so it must not be
reachable by client roles even while RLS is enabled. No table structure, data,
RLS state or policy is changed. The downgrade restores the exact original ACLs.

Revision ID: c036665f1f41
Revises: 73d0a6c680dc
Create Date: 2026-12-14 14:06:08.031154

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'c036665f1f41'
down_revision: Union[str, Sequence[str], None] = '73d0a6c680dc'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Every public table the client roles must not touch.
_TABLES = (
    "alembic_version",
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
)

_ROLES = "anon, authenticated, service_role"


def _client_privileges() -> str | None:
    """Privileges to revoke, or None when not running on PostgreSQL.

    MAINTAIN only exists on PostgreSQL 17+. SQLite (unit tests) is a no-op.
    """
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return None

    version_info = bind.dialect.server_version_info
    # Offline SQL generation has no server version; assume a modern server
    # (this project targets PostgreSQL 17.12).
    if version_info is not None and version_info < (17,):
        return "TRUNCATE, REFERENCES, TRIGGER"
    return "TRUNCATE, REFERENCES, TRIGGER, MAINTAIN"


def upgrade() -> None:
    privileges = _client_privileges()
    if privileges is None:
        return

    for table in _TABLES:
        op.execute(
            f"REVOKE {privileges} ON TABLE public.{table} FROM {_ROLES}"
        )

    # Future tables created by postgres in public must not re-grant these.
    # Only schema-specific default ACLs exist for postgres (no global ones),
    # so the IN SCHEMA public form is the one that actually applies.
    op.execute(
        "ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public "
        f"REVOKE {privileges} ON TABLES FROM {_ROLES}"
    )


def downgrade() -> None:
    privileges = _client_privileges()
    if privileges is None:
        return

    # Restore the exact pre-migration ACL: every table had Dxtm for all three
    # roles, and the public table default ACL had the same four privileges.
    for table in _TABLES:
        op.execute(f"GRANT {privileges} ON TABLE public.{table} TO {_ROLES}")

    op.execute(
        "ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public "
        f"GRANT {privileges} ON TABLES TO {_ROLES}"
    )
