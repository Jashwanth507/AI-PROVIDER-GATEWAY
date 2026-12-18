"""promote the project owner's existing account to super admin

Requested by the project owner on 2026-12-18 because the production database
is not reachable for running ``scripts.promote_admin`` by hand. Data-only:

* promotes the account only if it already exists and is active;
* never creates an account, never touches any other user;
* records an ``admin.promote`` audit-log row, like ``scripts.promote_admin``;
* downgrade is a no-op (demoting an admin must be a deliberate manual step).

Revision ID: e5a1c3d7f9b2
Revises: b7e3f1a9c2d4
Create Date: 2026-12-18 06:10:00.000000

"""
import uuid
from datetime import datetime, timezone
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e5a1c3d7f9b2"
down_revision: Union[str, Sequence[str], None] = "b7e3f1a9c2d4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OWNER_EMAIL = "jashwanthrishivarma@gmail.com"

users = sa.table(
    "users",
    sa.column("id", sa.Uuid()),
    sa.column("email", sa.String()),
    sa.column("role", sa.String()),
    sa.column("status", sa.String()),
)
audit_logs = sa.table(
    "audit_logs",
    sa.column("id", sa.Uuid()),
    sa.column("actor_user_id", sa.Uuid()),
    sa.column("actor_email", sa.String()),
    sa.column("action", sa.String()),
    sa.column("target_type", sa.String()),
    sa.column("target_id", sa.String()),
    sa.column("before", sa.JSON()),
    sa.column("after", sa.JSON()),
    sa.column("created_at", sa.DateTime(timezone=True)),
)


def promote(conn: sa.engine.Connection, email: str = OWNER_EMAIL) -> bool:
    row = conn.execute(
        sa.select(users.c.id, users.c.role, users.c.status).where(
            sa.func.lower(users.c.email) == email.lower()
        )
    ).first()
    if row is None or row.status != "active" or row.role == "super_admin":
        return False
    conn.execute(users.update().where(users.c.id == row.id).values(role="super_admin"))
    conn.execute(
        audit_logs.insert().values(
            id=uuid.uuid4(),
            actor_user_id=None,
            actor_email=None,
            action="admin.promote",
            target_type="user",
            target_id=str(row.id),
            before={"role": row.role},
            after={"role": "super_admin", "via": "migration e5a1c3d7f9b2 (owner request)"},
            created_at=datetime.now(timezone.utc),
        )
    )
    return True


def upgrade() -> None:
    promote(op.get_bind())


def downgrade() -> None:
    pass
