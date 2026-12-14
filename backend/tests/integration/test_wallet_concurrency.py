"""PostgreSQL-only wallet concurrency tests.

These require a DISPOSABLE PostgreSQL database because the module creates and
drops its schema:

    $env:WALLET_TEST_DATABASE_URL = "postgresql+psycopg://user:pass@host:5432/gateway_wallet_test"
    python -m pytest tests/integration/test_wallet_concurrency.py -m integration -s

Guards: the database name must contain "test", and the URL must not identify
the application's configured database (compared by host/port/database after
URL parsing, in addition to the exact-string check). Never point this at
production Supabase. SQLite cannot prove row-locking behaviour, so these
tests never run on it.

Every worker thread uses its own session from the engine pool, i.e. a real
separate PostgreSQL connection, synchronized with a threading.Barrier so the
racing transactions genuinely overlap on the server.
"""

from __future__ import annotations

import os
import threading
import uuid
from decimal import Decimal
from urllib.parse import urlparse

import pytest

if os.getenv("WALLET_TEST_DATABASE_URL"):
    from sqlalchemy import create_engine, func, select
    from sqlalchemy.orm import sessionmaker

    import app.models  # noqa: F401  (registers metadata)
    from app.auth.context import UserContext
    from app.db.base import Base
    from app.models import (
        ApiRequest,
        Tenant,
        TenantStatus,
        Transaction,
        TransactionStatus,
        TransactionType,
        UsageRecord,
        Wallet,
        WalletStatus,
    )
    from app.services import reconciliation as reconciliation_service
    from app.services import wallet as wallet_service
    from app.services.pricing import calculate_developer_charge, configure_model_price
    from tests.factories import (
        create_api_key,
        create_model,
        create_provider,
        create_tenant,
        create_user,
        create_wallet,
    )

TEST_URL = os.getenv("WALLET_TEST_DATABASE_URL")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not TEST_URL,
        reason="WALLET_TEST_DATABASE_URL is not set (disposable PostgreSQL required)",
    ),
]


def _database_name(url: str) -> str:
    return urlparse(url.replace("postgresql+psycopg", "postgresql")).path.lstrip("/")


def _identity(url: str) -> tuple[str | None, int, str]:
    """(host, port, database) identity of a PostgreSQL URL; never credentials."""
    parsed = urlparse(url.replace("postgresql+psycopg", "postgresql"))
    return (
        (parsed.hostname or "").lower(),
        parsed.port or 5432,
        parsed.path.lstrip("/").lower(),
    )


@pytest.fixture(scope="module")
def pg_engine():
    if TEST_URL is None:
        pytest.skip("no disposable PostgreSQL URL")

    if "test" not in _database_name(TEST_URL).lower():
        pytest.skip("refusing destructive test: database name must contain 'test'")

    from app.core.config import settings

    test_identity = _identity(TEST_URL)
    print(f"[pg-concurrency] disposable target host={test_identity[0]} "
          f"port={test_identity[1]} database={test_identity[2]}")

    if settings.database_url is not None:
        app_identity = (
            (settings.database_url.host or "").lower(),
            settings.database_url.port or 5432,
            (settings.database_url.database or "").lower(),
        )
        print(f"[pg-concurrency] application database host={app_identity[0]} "
              f"port={app_identity[1]} database={app_identity[2]}")
        # Exact-string check (original guard) plus parsed-identity check:
        # different password/query formatting must not disguise the same DB.
        if TEST_URL == settings.database_url.render_as_string(hide_password=False):
            pytest.skip("refusing to run against the application database")
        if test_identity == app_identity:
            pytest.skip(
                "refusing to run against the application database "
                "(same host/port/database after URL parsing)"
            )

    engine = create_engine(TEST_URL, pool_size=10, max_overflow=10, pool_timeout=30)
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    try:
        yield engine
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def _factory(engine):
    return sessionmaker(bind=engine, expire_on_commit=False)


def _seed_wallet(factory, balance: str = "100") -> uuid.UUID:
    with factory() as session:
        tenant = Tenant(
            name=f"concurrency-{uuid.uuid4().hex[:8]}",
            slug=f"concurrency-{uuid.uuid4().hex[:8]}",
            status=TenantStatus.ACTIVE,
        )
        session.add(tenant)
        session.flush()
        session.add(
            Wallet(
                tenant_id=tenant.id,
                balance=Decimal(balance),
                reserved_balance=Decimal("0"),
                currency="INR",
                status=WalletStatus.ACTIVE,
            )
        )
        session.commit()
        return tenant.id


def _run_threads(workers: list) -> None:
    threads = [threading.Thread(target=worker) for worker in workers]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert all(not thread.is_alive() for thread in threads)


def _wallet(factory, tenant_id: uuid.UUID) -> Wallet:
    with factory() as session:
        wallet = session.scalar(
            select(Wallet).where(Wallet.tenant_id == tenant_id)
        )
        session.refresh(wallet)
        return wallet


def _ledger(factory, tenant_id: uuid.UUID, **filters) -> list[Transaction]:
    """All ledger rows for one tenant (optionally filtered), tenant-scoped."""
    with factory() as session:
        stmt = select(Transaction).where(Transaction.tenant_id == tenant_id)
        if "transaction_type" in filters:
            stmt = stmt.where(
                Transaction.transaction_type == filters["transaction_type"]
            )
        if "reference_id" in filters:
            stmt = stmt.where(Transaction.reference_id == filters["reference_id"])
        return list(session.scalars(stmt).all())


def _seed_recon(factory, request_id: str, *, mode: str):
    """Seed a reconciliation_required request for admin-action races.

    mode="settle": trusted usage exists (100k in / 50k out at 10/20 per M
    => charge 2.000000 against a 60 reservation on a 100 wallet).
    mode="release": no usage, deterministic provider rejection (400).
    Returns a namespace of ids needed by the workers.
    """
    from types import SimpleNamespace

    with factory() as session:
        tenant = create_tenant(session)
        user = create_user(session, tenant)
        api_key = create_api_key(session, tenant)
        provider = create_provider(session)
        model = create_model(session, provider, model_name="pg-recon-model")
        session.commit()
        price = configure_model_price(
            session,
            model_id=model.id,
            input_price_per_million=Decimal("10"),
            output_price_per_million=Decimal("20"),
        )
        create_wallet(session, tenant, balance=Decimal("100"))
        session.commit()

        reservation = wallet_service.reserve(
            session,
            tenant_id=tenant.id,
            amount=Decimal("60"),
            gateway_request_id=request_id,
        )
        if mode == "settle":
            status_code, error_type, served = 502, "SettlementRecordingFailed", "pg-recon-model"
        else:
            status_code, error_type, served = 400, "ProviderInvalidRequest", None
        request = ApiRequest(
            tenant_id=tenant.id,
            api_key_id=api_key.id,
            user_id=user.id,
            request_id=request_id,
            upstream_request_id=None,
            requested_model="pg-recon-model",
            served_model=served,
            model_name="pg-recon-model",
            provider_name=provider.provider_type,
            status_code=status_code,
            latency_ms=25,
            error_type=error_type,
            routing_metadata={"strategy": "priority", "attempts": [{"provider": "mock"}]},
            stream_status=None,
            billing_status="reconciliation_required",
            reservation_id=reservation.id,
            currency=price.currency,
            pricing_version=price.version,
        )
        session.add(request)
        session.commit()

        usage_id = None
        if mode == "settle":
            input_cost, output_cost, total_cost = calculate_developer_charge(
                price, input_tokens=100_000, output_tokens=50_000
            )
            usage = UsageRecord(
                tenant_id=tenant.id,
                api_key_id=api_key.id,
                provider_id=provider.id,
                model_id=model.id,
                provider_name=provider.provider_type,
                model_name="pg-recon-model",
                request_id=request_id,
                upstream_request_id=None,
                input_tokens=100_000,
                output_tokens=50_000,
                total_tokens=150_000,
                input_cost=input_cost,
                output_cost=output_cost,
                total_cost=total_cost,
                currency=price.currency,
                pricing_version=price.version,
            )
            session.add(usage)
            session.commit()
            usage_id = usage.id

        admin = UserContext(
            user_id=user.id,
            tenant_id=tenant.id,
            role="super_admin",
            email="pg-admin@example.com",
        )
        return SimpleNamespace(
            tenant_id=tenant.id,
            usage_id=usage_id,
            admin=admin,
            request_id=request_id,
        )


def _request_row(factory, tenant_id: uuid.UUID, request_id: str) -> ApiRequest:
    with factory() as session:
        row = session.scalar(
            select(ApiRequest).where(
                ApiRequest.tenant_id == tenant_id,
                ApiRequest.request_id == request_id,
            )
        )
        session.refresh(row)
        return row


def _audit(factory, tenant_id: uuid.UUID, request_id: str) -> list[dict]:
    row = _request_row(factory, tenant_id, request_id)
    metadata = row.routing_metadata or {}
    return metadata.get("reconciliation_actions", [])


# ---------------------------------------------------------------------------
# A. Two simultaneous 60 reservations against a 100 wallet: exactly one wins
# ---------------------------------------------------------------------------


def test_concurrent_reservations_cannot_overspend(pg_engine) -> None:
    factory = _factory(pg_engine)
    tenant_id = _seed_wallet(factory)
    barrier = threading.Barrier(2)
    successes: list[uuid.UUID] = []
    failures: list[str] = []

    def worker(request_id: str) -> None:
        session = factory()
        try:
            barrier.wait(timeout=15)
            transaction = wallet_service.reserve(
                session,
                tenant_id=tenant_id,
                amount=Decimal("60"),
                gateway_request_id=request_id,
            )
            successes.append(transaction.id)
        except wallet_service.InsufficientBalance:
            failures.append(request_id)
        finally:
            session.close()

    _run_threads(
        [lambda: worker("gw-concurrent-1"), lambda: worker("gw-concurrent-2")]
    )

    assert len(successes) == 1
    assert len(failures) == 1

    wallet = _wallet(factory, tenant_id)
    assert wallet.balance == Decimal("100")
    assert wallet.reserved_balance == Decimal("60")
    assert wallet.balance - wallet.reserved_balance == Decimal("40")

    rows = _ledger(factory, tenant_id, transaction_type=TransactionType.RESERVATION)
    assert len(rows) == 1
    assert rows[0].tenant_id == tenant_id
    assert rows[0].status is TransactionStatus.PENDING
    assert rows[0].amount == Decimal("60")
    winner_key = rows[0].idempotency_key
    assert winner_key in ("reserve:gw-concurrent-1", "reserve:gw-concurrent-2")
    loser_key = (
        "reserve:gw-concurrent-2"
        if winner_key.endswith("gw-concurrent-1")
        else "reserve:gw-concurrent-1"
    )
    assert _ledger(factory, tenant_id, reference_id=loser_key.split(":", 1)[1]) == []


# ---------------------------------------------------------------------------
# B. Many concurrent reservations never exceed available funds
# ---------------------------------------------------------------------------


def test_multiple_concurrent_reservations_never_exceed_available(pg_engine) -> None:
    factory = _factory(pg_engine)
    tenant_id = _seed_wallet(factory, balance="100")
    barrier = threading.Barrier(6)
    successes: list[str] = []
    failures: list[str] = []
    unexpected: list[Exception] = []

    def make_worker(index: int):
        def worker() -> None:
            session = factory()
            try:
                barrier.wait(timeout=15)
                wallet_service.reserve(
                    session,
                    tenant_id=tenant_id,
                    amount=Decimal("30"),
                    gateway_request_id=f"gw-multi-{index}",
                )
                successes.append(f"gw-multi-{index}")
            except wallet_service.InsufficientBalance:
                failures.append(f"gw-multi-{index}")
            except Exception as exc:  # recorded, asserted below
                unexpected.append(exc)
            finally:
                session.close()

        return worker

    _run_threads([make_worker(i) for i in range(6)])

    assert unexpected == []
    assert len(successes) == 3  # 3 x 30 = 90 <= 100; a 4th would exceed it
    assert len(failures) == 3

    wallet = _wallet(factory, tenant_id)
    assert wallet.balance == Decimal("100")
    assert wallet.reserved_balance == Decimal("90")
    assert wallet.balance - wallet.reserved_balance == Decimal("10")
    assert wallet.reserved_balance <= wallet.balance

    rows = _ledger(factory, tenant_id, transaction_type=TransactionType.RESERVATION)
    assert len(rows) == 3
    assert sum(row.amount for row in rows) == Decimal("90")
    keys = {row.idempotency_key for row in rows}
    assert keys == {f"reserve:{request_id}" for request_id in successes}
    assert all(row.status is TransactionStatus.PENDING for row in rows)


# ---------------------------------------------------------------------------
# C. Concurrent duplicate settlement: exactly one effective charge
# ---------------------------------------------------------------------------


def test_concurrent_duplicate_settlement_charges_once(pg_engine) -> None:
    factory = _factory(pg_engine)
    tenant_id = _seed_wallet(factory)

    with factory() as session:
        wallet_service.reserve(
            session,
            tenant_id=tenant_id,
            amount=Decimal("60"),
            gateway_request_id="gw-settle-once",
        )

    barrier = threading.Barrier(2)
    results: list[uuid.UUID | None] = []
    errors: list[Exception] = []

    def worker() -> None:
        session = factory()
        try:
            barrier.wait(timeout=15)
            outcome = wallet_service.settle(
                session,
                tenant_id=tenant_id,
                gateway_request_id="gw-settle-once",
                charge=Decimal("10"),
            )
            results.append(outcome.settlement_transaction_id)
        except Exception as exc:  # recorded, asserted empty below
            errors.append(exc)
        finally:
            session.close()

    _run_threads([worker, worker])

    assert errors == []
    assert len(results) == 2
    assert len(set(results)) == 1  # both callers observe the same settlement

    wallet = _wallet(factory, tenant_id)
    assert wallet.balance == Decimal("90")
    assert wallet.reserved_balance == Decimal("0")

    settlements = _ledger(factory, tenant_id, transaction_type=TransactionType.SETTLEMENT)
    assert len(settlements) == 1
    assert settlements[0].idempotency_key == "settle:gw-settle-once"
    assert settlements[0].amount == Decimal("10")
    assert settlements[0].id == results[0]

    releases = _ledger(factory, tenant_id, transaction_type=TransactionType.RELEASE)
    assert len(releases) == 1  # unused remainder of the one settlement
    assert releases[0].idempotency_key == "release:gw-settle-once"
    assert releases[0].amount == Decimal("50")

    reservations = _ledger(
        factory, tenant_id, transaction_type=TransactionType.RESERVATION
    )
    assert len(reservations) == 1
    assert reservations[0].status is TransactionStatus.COMPLETED


# ---------------------------------------------------------------------------
# D. Concurrent release vs settlement: exactly one terminal outcome
# ---------------------------------------------------------------------------


def test_concurrent_release_and_settlement_do_not_double_apply(
    pg_engine,
) -> None:
    factory = _factory(pg_engine)
    tenant_id = _seed_wallet(factory)

    with factory() as session:
        wallet_service.reserve(
            session,
            tenant_id=tenant_id,
            amount=Decimal("60"),
            gateway_request_id="gw-release-settle",
        )

    barrier = threading.Barrier(2)
    errors: list[Exception] = []

    def release_worker() -> None:
        session = factory()
        try:
            barrier.wait(timeout=15)
            wallet_service.release(
                session, tenant_id=tenant_id, gateway_request_id="gw-release-settle"
            )
        except Exception as exc:
            errors.append(exc)
            session.rollback()
        finally:
            session.close()

    def settle_worker() -> None:
        session = factory()
        try:
            barrier.wait(timeout=15)
            wallet_service.settle(
                session,
                tenant_id=tenant_id,
                gateway_request_id="gw-release-settle",
                charge=Decimal("10"),
            )
        except Exception as exc:
            # Losing the race must never leave a partial charge. The wallet
            # CHECK constraints (reserved >= 0) make a late settle fail.
            errors.append(exc)
            session.rollback()
        finally:
            session.close()

    _run_threads([release_worker, settle_worker])

    wallet = _wallet(factory, tenant_id)
    settlement_rows = _ledger(
        factory, tenant_id, transaction_type=TransactionType.SETTLEMENT
    )
    release_rows = _ledger(
        factory, tenant_id, transaction_type=TransactionType.RELEASE
    )
    reservations = _ledger(
        factory, tenant_id, transaction_type=TransactionType.RESERVATION
    )

    assert wallet.reserved_balance == Decimal("0")
    assert wallet.balance >= 0
    assert len(reservations) == 1
    assert reservations[0].status is TransactionStatus.COMPLETED
    assert len(release_rows) == 1  # full release OR settlement remainder

    if settlement_rows:
        # Settlement won: charged exactly once, remainder released once.
        assert len(settlement_rows) == 1
        assert settlement_rows[0].amount == Decimal("10")
        assert settlement_rows[0].idempotency_key == "settle:gw-release-settle"
        assert release_rows[0].amount == Decimal("50")
        assert wallet.balance == Decimal("90")
    else:
        # Release won: no charge at all, full hold returned exactly once.
        # (A settle attempted afterwards rolls back on the CHECK constraint.)
        assert release_rows[0].amount == Decimal("60")
        assert wallet.balance == Decimal("100")


# ---------------------------------------------------------------------------
# E. Concurrent credits: no lost updates; duplicate op credits once
# ---------------------------------------------------------------------------


def test_concurrent_credits_do_not_lose_updates(pg_engine) -> None:
    factory = _factory(pg_engine)
    tenant_id = _seed_wallet(factory, balance="100")
    barrier = threading.Barrier(4)
    errors: list[Exception] = []

    def make_worker(index: int):
        def worker() -> None:
            session = factory()
            try:
                barrier.wait(timeout=15)
                wallet_service.credit(
                    session,
                    tenant_id=tenant_id,
                    amount=Decimal("25"),
                    reason="Concurrent credit test",
                    operation_id=f"pg-credit-{index}",
                )
            except Exception as exc:  # recorded, asserted below
                errors.append(exc)
            finally:
                session.close()

        return worker

    _run_threads([make_worker(i) for i in range(4)])
    assert errors == []

    wallet = _wallet(factory, tenant_id)
    assert wallet.balance == Decimal("200")  # 100 + 4*25, nothing lost
    assert wallet.reserved_balance == Decimal("0")

    rows = _ledger(factory, tenant_id, transaction_type=TransactionType.CREDIT)
    assert len(rows) == 4
    assert {row.idempotency_key for row in rows} == {
        f"credit:pg-credit-{i}" for i in range(4)
    }
    # Serialized by the wallet row lock: available balances form 100->200.
    assert {row.balance_after for row in rows} == {
        Decimal("125"), Decimal("150"), Decimal("175"), Decimal("200")
    }

    # Same operation_id racing itself must credit exactly once.
    barrier2 = threading.Barrier(2)

    def duplicate_worker() -> None:
        session = factory()
        try:
            barrier2.wait(timeout=15)
            wallet_service.credit(
                session,
                tenant_id=tenant_id,
                amount=Decimal("25"),
                reason="Duplicate credit test",
                operation_id="pg-credit-duplicate",
            )
        except Exception as exc:  # recorded, asserted below
            errors.append(exc)
        finally:
            session.close()

    _run_threads([duplicate_worker, duplicate_worker])
    assert errors == []

    wallet = _wallet(factory, tenant_id)
    assert wallet.balance == Decimal("225")
    duplicates = [
        row
        for row in _ledger(factory, tenant_id, transaction_type=TransactionType.CREDIT)
        if row.idempotency_key == "credit:pg-credit-duplicate"
    ]
    assert len(duplicates) == 1


# ---------------------------------------------------------------------------
# F/G. Concurrent duplicate admin reconciliation actions
# ---------------------------------------------------------------------------


def test_concurrent_duplicate_reconciliation_settlement_charges_once(
    pg_engine,
) -> None:
    factory = _factory(pg_engine)
    seeded = _seed_recon(factory, "gw-pg-recon-settle", mode="settle")
    barrier = threading.Barrier(2)
    results = []
    errors: list[Exception] = []

    def worker() -> None:
        session = factory()
        try:
            barrier.wait(timeout=15)
            results.append(
                reconciliation_service.settle_request(
                    session,
                    gateway_request_id=seeded.request_id,
                    admin=seeded.admin,
                    reason="Concurrent reconciliation settlement test",
                    expected_usage_record_id=seeded.usage_id,
                    confirm=True,
                )
            )
        except Exception as exc:  # recorded, asserted below
            errors.append(exc)
        finally:
            session.close()

    _run_threads([worker, worker])

    assert errors == []
    assert len(results) == 2
    assert sorted(result.idempotent for result in results) == [False, True]
    assert results[0].ledger_reference == results[1].ledger_reference

    wallet = _wallet(factory, seeded.tenant_id)
    assert wallet.balance == Decimal("98")
    assert wallet.reserved_balance == Decimal("0")

    settlements = _ledger(
        factory, seeded.tenant_id, transaction_type=TransactionType.SETTLEMENT
    )
    assert len(settlements) == 1
    assert settlements[0].idempotency_key == "settle:gw-pg-recon-settle"
    assert settlements[0].amount == Decimal("2")
    assert settlements[0].id == results[0].ledger_reference

    releases = _ledger(
        factory, seeded.tenant_id, transaction_type=TransactionType.RELEASE
    )
    assert len(releases) == 1
    assert releases[0].amount == Decimal("58")

    row = _request_row(factory, seeded.tenant_id, seeded.request_id)
    assert row.billing_status == "settled"
    assert row.developer_charge == Decimal("2")

    audit = _audit(factory, seeded.tenant_id, seeded.request_id)
    assert [entry["action"] for entry in audit] == ["settle"]
    assert row.routing_metadata["strategy"] == "priority"
    assert row.routing_metadata["attempts"] == [{"provider": "mock"}]


def test_concurrent_duplicate_reconciliation_release_releases_once(
    pg_engine,
) -> None:
    factory = _factory(pg_engine)
    seeded = _seed_recon(factory, "gw-pg-recon-release", mode="release")
    barrier = threading.Barrier(2)
    results = []
    errors: list[Exception] = []

    def worker() -> None:
        session = factory()
        try:
            barrier.wait(timeout=15)
            results.append(
                reconciliation_service.release_request(
                    session,
                    gateway_request_id=seeded.request_id,
                    admin=seeded.admin,
                    reason="Concurrent reconciliation release test",
                    evidence="provider-log: confirmed pre-billing rejection",
                    confirm=True,
                )
            )
        except Exception as exc:  # recorded, asserted below
            errors.append(exc)
        finally:
            session.close()

    _run_threads([worker, worker])

    assert errors == []
    assert len(results) == 2
    assert sorted(result.idempotent for result in results) == [False, True]
    assert results[0].ledger_reference == results[1].ledger_reference

    wallet = _wallet(factory, seeded.tenant_id)
    assert wallet.balance == Decimal("100")
    assert wallet.reserved_balance == Decimal("0")

    releases = _ledger(
        factory, seeded.tenant_id, transaction_type=TransactionType.RELEASE
    )
    assert len(releases) == 1
    assert releases[0].idempotency_key == "release:gw-pg-recon-release"
    assert releases[0].amount == Decimal("60")
    assert _ledger(
        factory, seeded.tenant_id, transaction_type=TransactionType.SETTLEMENT
    ) == []

    row = _request_row(factory, seeded.tenant_id, seeded.request_id)
    assert row.billing_status == "released"
    assert row.developer_charge is None

    audit = _audit(factory, seeded.tenant_id, seeded.request_id)
    assert [entry["action"] for entry in audit] == ["release"]
    assert row.routing_metadata["strategy"] == "priority"


# ---------------------------------------------------------------------------
# Audit integrity under concurrency (reconciliation metadata appends)
# ---------------------------------------------------------------------------


def test_concurrent_keep_pending_preserves_both_audit_entries(pg_engine) -> None:
    factory = _factory(pg_engine)
    seeded = _seed_recon(factory, "gw-pg-audit-keep", mode="settle")
    barrier = threading.Barrier(2)
    errors: list[Exception] = []

    def make_worker(reason: str):
        def worker() -> None:
            session = factory()
            try:
                barrier.wait(timeout=15)
                reconciliation_service.keep_pending(
                    session,
                    gateway_request_id=seeded.request_id,
                    admin=seeded.admin,
                    reason=reason,
                    note=f"from {reason}",
                )
            except Exception as exc:  # recorded, asserted below
                errors.append(exc)
            finally:
                session.close()

        return worker

    _run_threads(
        [
            make_worker("First concurrent review note"),
            make_worker("Second concurrent review note"),
        ]
    )

    assert errors == []
    wallet = _wallet(factory, seeded.tenant_id)
    assert wallet.balance == Decimal("100")
    assert wallet.reserved_balance == Decimal("60")  # untouched

    audit = _audit(factory, seeded.tenant_id, seeded.request_id)
    assert len(audit) == 2  # neither append overwrote the other
    assert {entry["reason"] for entry in audit} == {
        "First concurrent review note",
        "Second concurrent review note",
    }
    assert all(entry["action"] == "keep_pending" for entry in audit)
    row = _request_row(factory, seeded.tenant_id, seeded.request_id)
    assert row.billing_status == "reconciliation_required"
    assert row.routing_metadata["strategy"] == "priority"
    assert row.routing_metadata["attempts"] == [{"provider": "mock"}]


def test_concurrent_keep_pending_and_settle_do_not_lose_audit(pg_engine) -> None:
    factory = _factory(pg_engine)
    seeded = _seed_recon(factory, "gw-pg-audit-race", mode="settle")
    barrier = threading.Barrier(2)
    keep_outcome: list[str] = []
    settle_errors: list[Exception] = []

    def keep_worker() -> None:
        session = factory()
        try:
            barrier.wait(timeout=15)
            reconciliation_service.keep_pending(
                session,
                gateway_request_id=seeded.request_id,
                admin=seeded.admin,
                reason="Review recorded during settlement race",
            )
            keep_outcome.append("kept")
        except reconciliation_service.NotReconcilable:
            keep_outcome.append("rejected")
        finally:
            session.close()

    def settle_worker() -> None:
        session = factory()
        try:
            barrier.wait(timeout=15)
            reconciliation_service.settle_request(
                session,
                gateway_request_id=seeded.request_id,
                admin=seeded.admin,
                reason="Settlement during keep-pending race",
                expected_usage_record_id=seeded.usage_id,
                confirm=True,
            )
        except Exception as exc:  # recorded, asserted below
            settle_errors.append(exc)
        finally:
            session.close()

    _run_threads([keep_worker, settle_worker])

    assert settle_errors == []
    assert keep_outcome in (["kept"], ["rejected"])

    wallet = _wallet(factory, seeded.tenant_id)
    assert wallet.balance == Decimal("98")
    assert wallet.reserved_balance == Decimal("0")
    settlements = _ledger(
        factory, seeded.tenant_id, transaction_type=TransactionType.SETTLEMENT
    )
    assert len(settlements) == 1

    audit = _audit(factory, seeded.tenant_id, seeded.request_id)
    actions = [entry["action"] for entry in audit]
    assert actions.count("settle") == 1
    # keep_pending either landed first (kept, then settle appended after it)
    # or was cleanly rejected after settlement committed. Never lost silently.
    if keep_outcome == ["kept"]:
        assert actions == ["keep_pending", "settle"]
    else:
        assert actions == ["settle"]
    row = _request_row(factory, seeded.tenant_id, seeded.request_id)
    assert row.billing_status == "settled"
    assert row.routing_metadata["strategy"] == "priority"


# ---------------------------------------------------------------------------
# Rollback and tenant isolation
# ---------------------------------------------------------------------------


def test_rolled_back_settlement_leaves_reservation_intact(pg_engine) -> None:
    factory = _factory(pg_engine)
    tenant_id = _seed_wallet(factory)

    with factory() as session:
        wallet_service.reserve(
            session,
            tenant_id=tenant_id,
            amount=Decimal("60"),
            gateway_request_id="gw-pg-rollback",
        )

    session = factory()
    try:
        wallet_service.settle(
            session,
            tenant_id=tenant_id,
            gateway_request_id="gw-pg-rollback",
            charge=Decimal("10"),
            commit=False,
        )
        session.rollback()  # simulate caller failure before the real commit
    finally:
        session.close()

    wallet = _wallet(factory, tenant_id)
    assert wallet.balance == Decimal("100")
    assert wallet.reserved_balance == Decimal("60")
    assert _ledger(
        factory, tenant_id, transaction_type=TransactionType.SETTLEMENT
    ) == []
    assert _ledger(
        factory, tenant_id, transaction_type=TransactionType.RELEASE
    ) == []
    reservations = _ledger(
        factory, tenant_id, transaction_type=TransactionType.RESERVATION
    )
    assert len(reservations) == 1
    assert reservations[0].status is TransactionStatus.PENDING

    # The reservation is still usable: a later proper settle succeeds once.
    with factory() as session:
        wallet_service.settle(
            session,
            tenant_id=tenant_id,
            gateway_request_id="gw-pg-rollback",
            charge=Decimal("10"),
        )
    wallet = _wallet(factory, tenant_id)
    assert wallet.balance == Decimal("90")
    assert wallet.reserved_balance == Decimal("0")


def test_concurrent_work_is_tenant_isolated(pg_engine) -> None:
    factory = _factory(pg_engine)
    tenant_a = _seed_wallet(factory, balance="100")
    tenant_b = _seed_wallet(factory, balance="100")
    barrier = threading.Barrier(4)
    errors: list[Exception] = []

    def make_worker(tenant_id, action):
        def worker() -> None:
            session = factory()
            try:
                barrier.wait(timeout=15)
                if action == "reserve":
                    wallet_service.reserve(
                        session,
                        tenant_id=tenant_id,
                        amount=Decimal("60"),
                        gateway_request_id=f"gw-iso-{str(tenant_id)[:8]}",
                    )
                else:
                    wallet_service.credit(
                        session,
                        tenant_id=tenant_id,
                        amount=Decimal("25"),
                        reason="Isolation credit",
                        operation_id=f"iso-{str(tenant_id)[:8]}",
                    )
            except Exception as exc:  # recorded, asserted below
                errors.append(exc)
            finally:
                session.close()

        return worker

    _run_threads(
        [
            make_worker(tenant_a, "reserve"),
            make_worker(tenant_b, "reserve"),
            make_worker(tenant_a, "credit"),
            make_worker(tenant_b, "credit"),
        ]
    )
    assert errors == []

    for tenant_id in (tenant_a, tenant_b):
        wallet = _wallet(factory, tenant_id)
        assert wallet.balance == Decimal("125")
        assert wallet.reserved_balance == Decimal("60")
        rows = _ledger(factory, tenant_id)
        assert {row.tenant_id for row in rows} == {tenant_id}
        assert len(rows) == 2  # one reservation + one credit, own tenant only
