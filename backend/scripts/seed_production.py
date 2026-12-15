"""Production seed: platform super admin from env + Top Billing model sync.

No demo data (no demo tenants/users, no mock providers, no sample usage).

Usage (from backend/):

    $env:SUPER_ADMIN_EMAIL="ops@yourdomain.com"
    $env:SUPER_ADMIN_PASSWORD="<strong password>"
    python scripts/seed_production.py --yes

The super admin is the ONLY admin source; self-registered users never become
admins. Secrets are read from the environment and never printed.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import func, select  # noqa: E402

from app.auth.passwords import hash_password  # noqa: E402
from app.db.session import session_scope  # noqa: E402
from app.integrations.top_billing.client import TopBillingClient  # noqa: E402
from app.models import (  # noqa: E402
    Tenant,
    TenantStatus,
    User,
    UserRole,
    UserStatus,
    Wallet,
    WalletStatus,
)
from app.services import catalogue as catalogue_service  # noqa: E402


async def _sync_top_billing() -> None:
    async with TopBillingClient() as client:
        with session_scope() as session:
            report = await catalogue_service.sync_top_billing_catalogue(session, client)
    print(f"Top Billing sync: provider={report.provider} status={report.status}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--yes", action="store_true", help="skip the interactive confirmation")
    parser.add_argument("--skip-sync", action="store_true", help="only create the super admin")
    args = parser.parse_args()

    email = os.getenv("SUPER_ADMIN_EMAIL", "").strip().lower()
    password = os.getenv("SUPER_ADMIN_PASSWORD", "")
    if not email or len(password) < 8:
        print("SUPER_ADMIN_EMAIL and SUPER_ADMIN_PASSWORD (min 8 chars) are required.")
        return 2
    if not args.yes:
        answer = input(
            f"This creates/updates super admin {email} and syncs Top Billing models. Type SEED: "
        )
        if answer.strip() != "SEED":
            print("Aborted.")
            return 1

    with session_scope() as session:
        user = session.scalar(select(User).where(func.lower(User.email) == email))
        if user is not None:
            user.role = UserRole.SUPER_ADMIN
            user.status = UserStatus.ACTIVE
            print(f"Super admin already exists; role ensured for {email}")
        else:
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

    if not args.skip_sync:
        asyncio.run(_sync_top_billing())

    print("Production seed complete.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
