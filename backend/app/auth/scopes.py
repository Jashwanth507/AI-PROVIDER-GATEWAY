"""API key scope definitions and validation."""

from collections.abc import Iterable
from enum import StrEnum


class Scope(StrEnum):
    MODELS_READ = "models:read"
    GATEWAY_INVOKE = "gateway:invoke"


ALLOWED_SCOPES: frozenset[str] = frozenset(scope.value for scope in Scope)


def validate_scopes(scopes: Iterable[str]) -> list[str]:
    """Deduplicate scopes while preserving order and reject unknown values."""
    normalized = list(dict.fromkeys(scopes))
    unknown = set(normalized) - ALLOWED_SCOPES
    if unknown:
        raise ValueError(f"Unknown scopes: {', '.join(sorted(unknown))}")
    if not normalized:
        raise ValueError("At least one scope is required")
    return normalized
