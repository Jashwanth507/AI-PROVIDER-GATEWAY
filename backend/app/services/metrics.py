"""Prometheus-compatible operational metrics (text exposition format).

Deliberately dependency-free (no new monitoring stack): values are
derived per scrape from the authoritative DB records (Step 9 tables),
the circuit-breaker registry, and the SQLAlchemy pool. Labels are bounded
(outcome / error category / state / provider *type* from the breaker
registry) — never tenant ids, API keys, request ids, or other
high-cardinality / sensitive values. Money values are never exposed here;
financial reliability is counts only.
"""

from __future__ import annotations

import logging

from sqlalchemy import and_, case, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models import ApiRequest, Transaction, TransactionStatus
from app.routing.dependencies import get_circuit_breaker_registry
from app.services.analytics import _failed_condition, _success_condition

logger = logging.getLogger(__name__)


def _escape_label(value: str) -> str:
    return (
        value.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
    )


def _sample(name: str, labels: dict[str, str], value: float) -> str:
    if labels:
        rendered = ",".join(
            f'{key}="{_escape_label(str(val))}"' for key, val in sorted(labels.items())
        )
        return f"{name}{{{rendered}}} {value}"
    return f"{name} {value}"


def build_metrics_text(session: Session) -> str:
    lines: list[str] = []

    def emit(name: str, help_text: str, samples: list[str]) -> None:
        lines.append(f"# HELP {name} {help_text}")
        lines.append(f"# TYPE {name} gauge")
        lines.extend(samples)

    db_up = 1
    try:
        success = _success_condition()
        failed = _failed_condition()
        row = session.execute(
            select(
                func.count().label("total"),
                func.sum(case((success, 1), else_=0)).label("successful"),
                func.sum(case((failed, 1), else_=0)).label("failed"),
                func.sum(
                    case((ApiRequest.stream_status == "interrupted", 1), else_=0)
                ).label("interrupted"),
                func.avg(ApiRequest.latency_ms).label("avg_latency"),
            )
        ).mappings().first() or {}
        recon = session.execute(
            select(func.count()).select_from(ApiRequest).where(
                ApiRequest.billing_status == "reconciliation_required"
            )
        ).scalar()
        failed_tx = session.execute(
            select(func.count()).select_from(Transaction).where(
                Transaction.status == TransactionStatus.FAILED
            )
        ).scalar()
    except SQLAlchemyError:
        logger.warning("Metrics collection DB query failed", exc_info=True)
        db_up = 0
        row, recon, failed_tx = {}, 0, 0

    emit("gateway_db_up", "1 when the database answered during this scrape", [f"gateway_db_up {db_up}"])
    emit(
        "gateway_requests_total",
        "Cumulative recorded requests by outcome (derived from api_requests)",
        [
            _sample("gateway_requests_total", {"outcome": "success"}, int(row.get("successful") or 0)),
            _sample("gateway_requests_total", {"outcome": "failed"}, int(row.get("failed") or 0)),
            _sample("gateway_requests_total", {"outcome": "interrupted"}, int(row.get("interrupted") or 0)),
            _sample("gateway_requests_total", {"outcome": "total"}, int(row.get("total") or 0)),
        ],
    )
    emit(
        "gateway_reconciliation_required_requests",
        "Requests currently awaiting billing reconciliation",
        [f"gateway_reconciliation_required_requests {int(recon or 0)}"],
    )
    emit(
        "gateway_failed_transactions_total",
        "Ledger transactions in failed status (cumulative)",
        [f"gateway_failed_transactions_total {int(failed_tx or 0)}"],
    )
    if row.get("avg_latency") is not None:
        emit(
            "gateway_request_latency_avg_ms",
            "Average recorded request latency in milliseconds (cumulative)",
            [f"gateway_request_latency_avg_ms {float(row['avg_latency']):.3f}"],
        )

    snapshot = get_circuit_breaker_registry().snapshot()
    emit(
        "gateway_circuit_consecutive_failures",
        "Current consecutive failures per provider circuit breaker",
        [
            _sample(
                "gateway_circuit_consecutive_failures",
                {"provider": name},
                int(item.get("consecutive_failures") or 0),
            )
            for name, item in sorted(snapshot.items())
        ],
    )
    emit(
        "gateway_circuit_open",
        "1 when the provider circuit breaker is open",
        [
            _sample(
                "gateway_circuit_open",
                {"provider": name},
                1 if item.get("state") == "open" else 0,
            )
            for name, item in sorted(snapshot.items())
        ],
    )

    try:
        # Only report on an already-created engine: never lazily create one
        # (and never connect) just to scrape pool gauges.
        from app.db import session as _session_module

        existing_engine = _session_module._engine
        if existing_engine is not None:
            pool = existing_engine.pool
            emit(
                "gateway_db_pool_checked_out",
                "SQLAlchemy pool checked-out connections",
                [f"gateway_db_pool_checked_out {pool.checkedout()}"],
            )
            emit(
                "gateway_db_pool_size",
                "SQLAlchemy pool size plus overflow allowance",
                [f"gateway_db_pool_size {pool.size() + pool.overflow() + pool._max_overflow}"],
            )
    except Exception:
        logger.debug("Pool metrics unavailable", exc_info=True)

    try:
        from app.core.rate_limit import (
            rejection_counts,
            store_failure_count,
            store_up_cached,
        )
        from app.core.config import settings as _s

        emit(
            "gateway_rate_limit_rejections_total",
            "Requests rejected by rate limiting in this process",
            [
                _sample(
                    "gateway_rate_limit_rejections_total",
                    {"dimension": dim},
                    count,
                )
                for dim, count in sorted(rejection_counts().items())
            ],
        )
        emit(
            "gateway_rate_limit_store_up",
            "1 when the distributed rate-limit store is reachable (memory store always up)",
            [
                _sample(
                    "gateway_rate_limit_store_up",
                    {"backend": "redis" if _s.redis_url else "memory"},
                    1 if store_up_cached() else 0,
                )
            ],
        )
        emit(
            "gateway_rate_limit_store_failures_total",
            "Rate-limit store failures observed in this process",
            [f"gateway_rate_limit_store_failures_total {store_failure_count()}"],
        )
    except Exception:
        logger.debug("Rate-limit metrics unavailable", exc_info=True)

    return "\n".join(lines) + "\n"
