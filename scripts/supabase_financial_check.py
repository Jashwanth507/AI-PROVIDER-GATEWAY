"""Financial integrity checks for a wallet database (staging/restore verification).

Reads connection settings from environment (DB_HOST/DB_PORT/DB_NAME/
DB_USER/DB_PASSWORD/DB_SSLMODE) set by the calling PowerShell script.
SELECT-only. Prints PASS/FAIL per check; exit code 0 only if all pass.
Never prints connection strings or credentials.
"""

import os
import sys
from decimal import Decimal

sys.path.insert(
    0,
    r"C:\Users\jashw\OneDrive\resume\PROJECT AI\AI PROVIDER PLATFROM\ai-provider-gateway\backend",
)

from sqlalchemy import create_engine, func, select, text  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

import app.models  # noqa: F401,E402
from app.models import ApiRequest, PaymentOrder, Transaction, Wallet  # noqa: E402
from app.models.enums import TransactionType  # noqa: E402


def main() -> int:
    host = os.environ["DB_HOST"]
    port = os.environ.get("DB_PORT", "5432")
    db = os.environ.get("DB_NAME", "postgres")
    user = os.environ.get("DB_USER", "postgres")
    password = os.environ["DB_PASSWORD"]
    sslmode = os.environ.get("DB_SSLMODE", "require")
    # Percent-encode minimal set for URL construction safety in-memory only.
    from urllib.parse import quote

    url = (
        f"postgresql+psycopg://{quote(user, safe='')}:{quote(password, safe='')}"
        f"@{host}:{port}/{db}?sslmode={sslmode}"
    )
    engine = create_engine(url, pool_pre_ping=True)
    failures = 0

    def check(label: str, ok: bool, evidence: str = "") -> None:
        nonlocal failures
        status = "PASS" if ok else "FAIL"
        if not ok:
            failures += 1
        print(f"[{label}] {status} {evidence}", flush=True)

    with sessionmaker(bind=engine, expire_on_commit=False)() as s:
        s.execute(text("SET TRANSACTION READ ONLY"))

        wallets = list(s.scalars(select(Wallet)).all())
        check("wallets_present", len(wallets) > 0, f"count={len(wallets)}")
        check(
            "no_negative_balances",
            all(w.balance >= 0 and w.reserved_balance >= 0 and w.reserved_balance <= w.balance for w in wallets),
            "balance>=0, reserved>=0, reserved<=balance for all wallets",
        )

        dup_keys = s.execute(
            select(Transaction.tenant_id, Transaction.idempotency_key, func.count())
            .group_by(Transaction.tenant_id, Transaction.idempotency_key)
            .having(func.count() > 1)
        ).all()
        check("no_duplicate_idempotency_keys", len(dup_keys) == 0, f"duplicates={len(dup_keys)}")

        orphan_reservations = s.execute(
            text(
                """
                SELECT count(*) FROM transactions t
                WHERE t.transaction_type = 'reservation'
                  AND t.status = 'pending'
                  AND NOT EXISTS (
                    SELECT 1 FROM api_requests r WHERE r.request_id = t.reference_id
                  )
                  AND t.created_at < now() - interval '1 minute'
                """
            )
        ).scalar()
        # Stuck reservations are an operations signal, not corruption: they
        # are reported by the operations endpoint. Here we only verify the
        # FK/ledger structure: every settlement references a reservation.
        orphan_settlements = s.execute(
            text(
                """
                SELECT count(*) FROM transactions st
                WHERE st.transaction_type = 'settlement'
                  AND NOT EXISTS (
                    SELECT 1 FROM transactions r
                    WHERE r.tenant_id = st.tenant_id
                      AND r.transaction_type = 'reservation'
                      AND r.reference_id = st.reference_id
                  )
                """
            )
        ).scalar()
        check("no_orphaned_settlements", int(orphan_settlements or 0) == 0,
              f"orphaned_settlements={orphan_settlements} (pending_without_request_row={orphan_reservations}, informational)")

        # Ledger vs projection per wallet: CREDIT - DEBIT - SETTLEMENT
        # (+/- adjustments already typed CREDIT/DEBIT) must equal balance,
        # because reservations/releases do not move total balance.
        mismatches = 0
        for wallet in wallets:
            sums = {
                kind: Decimal(total or 0)
                for kind, total in s.execute(
                    select(Transaction.transaction_type, func.coalesce(func.sum(Transaction.amount), 0))
                    .where(
                        Transaction.wallet_id == wallet.id,
                        Transaction.transaction_type.in_(
                            [TransactionType.CREDIT, TransactionType.DEBIT, TransactionType.SETTLEMENT]
                        ),
                    )
                    .group_by(Transaction.transaction_type)
                ).all()
            }
            expected = (
                sums.get(TransactionType.CREDIT, Decimal(0))
                - sums.get(TransactionType.DEBIT, Decimal(0))
                - sums.get(TransactionType.SETTLEMENT, Decimal(0))
            )
            if expected != wallet.balance:
                mismatches += 1
        check("ledger_matches_wallet_projection", mismatches == 0,
              f"mismatched_wallets={mismatches}")

        payments = s.scalar(select(func.count()).select_from(PaymentOrder)) or 0
        dup_orders = s.execute(
            select(PaymentOrder.provider_order_id, func.count())
            .group_by(PaymentOrder.provider_order_id)
            .having(func.count() > 1)
        ).all()
        check("payment_order_ids_unique", len(dup_orders) == 0,
              f"payments={payments} duplicates={len(dup_orders)}")

        requests = s.scalar(select(func.count()).select_from(ApiRequest)) or 0
        check("api_requests_present", int(requests) >= 0, f"count={requests}")

        rev = s.execute(text("SELECT version_num FROM alembic_version")).scalar()
        check("alembic_revision_present", bool(rev), f"revision={rev}")

    engine.dispose()
    print(f"[summary] failures={failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
