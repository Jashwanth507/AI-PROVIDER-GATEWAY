"""Routing dependencies (circuit breaker registry is process-wide)."""

from functools import lru_cache

from fastapi import Depends
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import get_db
from app.providers.dependencies import get_provider_registry
from app.providers.registry import ProviderRegistry
from app.routing.engine import RoutingEngine
from app.routing.health import CircuitBreakerRegistry


@lru_cache
def get_circuit_breaker_registry() -> CircuitBreakerRegistry:
    """One breaker registry per process (shared health state)."""
    return CircuitBreakerRegistry(
        failure_threshold=settings.circuit_breaker_failure_threshold,
        recovery_timeout=settings.circuit_breaker_recovery_seconds,
    )


def get_routing_engine(
    db: Session = Depends(get_db),
    registry: ProviderRegistry = Depends(get_provider_registry),
    breakers: CircuitBreakerRegistry = Depends(get_circuit_breaker_registry),
) -> RoutingEngine:
    return RoutingEngine(session=db, registry=registry, breakers=breakers)
