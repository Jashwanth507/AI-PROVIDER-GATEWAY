"""Promote an existing user to super admin (operator CLI, audit-logged).

Usage (from backend/):

    python -m scripts.promote_admin <email>

There is deliberately no API or UI path to become an admin.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import func, select  # noqa: E402

from app.db.session import session_scope  # noqa: E402
from app.models import User, UserRole  # noqa: E402
from app.services import audit as audit_service  # noqa: E402


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("Usage: python -m scripts.promote_admin <email>")
        return 2
    email = argv[1].strip().lower()
    with session_scope() as session:
        user = session.scalar(select(User).where(func.lower(User.email) == email))
        if user is None:
            print(f"No user with email {email}")
            return 1
        if user.role is UserRole.SUPER_ADMIN:
            print(f"{email} is already a super admin")
            return 0
        before = {"role": user.role.value}
        user.role = UserRole.SUPER_ADMIN
        audit_service.record_audit(
            session,
            actor=None,
            action="admin.promote",
            target_type="user",
            target_id=str(user.id),
            before=before,
            after={"role": UserRole.SUPER_ADMIN.value, "via": "scripts.promote_admin"},
        )
        print(f"Promoted {email} to super admin (audit-logged)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
