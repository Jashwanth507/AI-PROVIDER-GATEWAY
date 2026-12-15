"""Create the platform super admin (official bootstrap).

Usage (from backend/):

    python -m scripts.create_superadmin

Reads SUPER_ADMIN_EMAIL and SUPER_ADMIN_PASSWORD from the process environment
or backend/.env. Idempotent: an existing user is promoted to super_admin.
The password is never printed.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import func, select  # noqa: E402

from app.auth.passwords import hash_password  # noqa: E402
from app.db.session import session_scope  # noqa: E402
from app.models import (  # noqa: E402
    Tenant,
    TenantStatus,
    User,
    UserRole,
    UserStatus,
    Wallet,
    WalletStatus,
)

BACKEND_DIR = Path(__file__).resolve().parents[1]


def load_dotenv_defaults() -> None:
    """Fill missing env vars from backend/.env (no extra dependency)."""
    env_file = BACKEND_DIR / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        name, value = stripped.split("=", 1)
        name = name.strip()
        if name and name not in os.environ:
            os.environ[name] = value.strip()


def main() -> int:
    load_dotenv_defaults()
    email = os.getenv("SUPER_ADMIN_EMAIL", "").strip().lower()
    password = os.getenv("SUPER_ADMIN_PASSWORD", "")
    if not email or len(password) < 8:
        print("Set SUPER_ADMIN_EMAIL and SUPER_ADMIN_PASSWORD (min 8 chars) in the environment or backend/.env.")
        return 2

    with session_scope() as session:
        user = session.scalar(select(User).where(func.lower(User.email) == email))
        if user is not None:
            user.role = UserRole.SUPER_ADMIN
            user.status = UserStatus.ACTIVE
            print(f"Super admin already exists; role ensured for {email}")
            return 0

        tenant = session.scalar(select(Tenant).where(Tenant.slug == "platform"))
        if tenant is None:
            tenant = Tenant(name="Platform", slug="platform", status=TenantStatus.ACTIVE)
            session.add(tenant)
            session.flush()
            session.add(
                Wallet(
                    tenant_id=tenant.id,
                    balance=0,
                    reserved_balance=0,
                    currency="INR",
                    status=WalletStatus.ACTIVE,
                )
            )
        session.add(
            User(
                tenant_id=tenant.id,
                email=email,
                full_name="Platform Admin",
                password_hash=hash_password(password),
                role=UserRole.SUPER_ADMIN,
                status=UserStatus.ACTIVE,
            )
        )
        print(f"Created super admin {email}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
