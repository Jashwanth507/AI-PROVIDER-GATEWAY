"""The owner-promotion data migration only touches the owner's existing, active account."""

import importlib.util
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AuditLog, User, UserRole, UserStatus
from tests.factories import create_tenant, create_user

_path = Path(__file__).resolve().parents[1] / "alembic/versions/e5a1c3d7f9b2_promote_owner_to_super_admin.py"
_spec = importlib.util.spec_from_file_location("promote_owner_migration", _path)
migration = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(migration)  # type: ignore[union-attr]

OWNER = migration.OWNER_EMAIL


def test_promotes_existing_owner_and_audits(db_engine):
    with Session(db_engine) as s:
        tenant = create_tenant(s)
        owner = create_user(s, tenant, email=OWNER.upper())
        other = create_user(s, tenant, email="someone@example.com")
        s.commit()
        owner_id, other_id = owner.id, other.id
    with db_engine.begin() as conn:
        assert migration.promote(conn) is True
    with Session(db_engine) as s:
        assert s.get(User, owner_id).role is UserRole.SUPER_ADMIN
        assert s.get(User, other_id).role is UserRole.DEVELOPER
        logs = s.scalars(select(AuditLog).where(AuditLog.action == "admin.promote")).all()
        assert [log.target_id for log in logs] == [str(owner_id)]
        assert logs[0].before == {"role": "developer"}


def test_noop_when_owner_missing_or_suspended_or_already_admin(db_engine):
    with db_engine.begin() as conn:
        assert migration.promote(conn) is False  # no such user: never created
    with Session(db_engine) as s:
        assert s.scalars(select(User)).all() == []
        tenant = create_tenant(s)
        create_user(s, tenant, email=OWNER, status=UserStatus.DISABLED)
        s.commit()
    with db_engine.begin() as conn:
        assert migration.promote(conn) is False
    with Session(db_engine) as s:
        assert s.scalars(select(User)).one().role is UserRole.DEVELOPER
        assert s.scalars(select(AuditLog)).all() == []


def test_noop_when_already_super_admin(db_engine):
    with Session(db_engine) as s:
        create_user(s, create_tenant(s), email=OWNER, role=UserRole.SUPER_ADMIN)
        s.commit()
    with db_engine.begin() as conn:
        assert migration.promote(conn) is False
    with Session(db_engine) as s:
        assert s.scalars(select(AuditLog)).all() == []
