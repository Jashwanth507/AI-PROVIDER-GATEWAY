from datetime import datetime, timezone

from fastapi import APIRouter, Response, status

from app.core.config import settings
from app.db.health import check_database_connection
from app.routing.dependencies import get_circuit_breaker_registry
from app.schemas.health import (
    CircuitBreakersHealthOut,
    ComponentHealthOut,
    DatabaseHealthResponse,
    HealthResponse,
    ReadinessResponse,
)

router = APIRouter(tags=["health"])


@router.get(
    "/health",
    response_model=HealthResponse,
    status_code=status.HTTP_200_OK,
    summary="Service health check",
)
def health_check() -> HealthResponse:
    """Liveness probe: confirms the API process is up and serving requests."""
    return HealthResponse(
        status="ok",
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.app_env,
    )


@router.get(
    "/health/db",
    response_model=DatabaseHealthResponse,
    summary="Database readiness check",
    responses={
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "model": DatabaseHealthResponse,
            "description": "Database is not configured or not reachable",
        }
    },
)
def database_health(response: Response) -> DatabaseHealthResponse:
    """Readiness probe: executes ``SELECT 1`` through the configured engine."""
    if not check_database_connection():
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return DatabaseHealthResponse(status="unavailable", database="unreachable")

    return DatabaseHealthResponse(status="ok", database="reachable")


@router.get(
    "/health/live",
    response_model=HealthResponse,
    summary="Liveness probe (process only, no dependencies)",
)
def live_check() -> HealthResponse:
    """Process is alive. Never depends on DB/providers/configured secrets."""
    return HealthResponse(
        status="ok",
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.app_env,
    )


@router.get(
    "/health/ready",
    response_model=ReadinessResponse,
    summary="Readiness probe (database, configuration, circuit breakers)",
)
def ready_check(response: Response) -> ReadinessResponse:
    """Report per-component readiness without secrets or stack traces.

    Overall ``ready`` when the configured database answers; ``degraded``
    (still 200) when the database is intentionally unconfigured (the app
    starts degraded by design); ``not_ready`` (503) when a configured
    database is unreachable.
    """
    configured = settings.database_configured
    if not configured:
        db_status = "not_configured"
    elif check_database_connection():
        db_status = "ok"
    else:
        db_status = "unavailable"

    snapshot = get_circuit_breaker_registry().snapshot()
    states = [str(item.get("state")) for item in snapshot.values()]
    breakers_status = "degraded" if "open" in states else "ok"

    if db_status == "unavailable":
        overall = "not_ready"
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    elif db_status == "not_configured" or breakers_status == "degraded":
        overall = "degraded"
    else:
        overall = "ready"

    return ReadinessResponse(
        status=overall,
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.app_env,
        timestamp=datetime.now(timezone.utc).isoformat(),
        components={
            "database": ComponentHealthOut(status=db_status),
            "configuration": ComponentHealthOut(status="ok"),
            "circuit_breakers": CircuitBreakersHealthOut(
                status=breakers_status,
                providers=len(snapshot),
                open=states.count("open"),
                half_open=states.count("half_open"),
            ),
        },
    )
