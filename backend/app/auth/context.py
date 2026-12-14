"""Authenticated request contexts.

Both contexts are derived from database records, never from client-supplied
tenant identifiers.
"""

import uuid
from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class UserContext:
    """Authenticated user (JWT)."""

    user_id: uuid.UUID
    tenant_id: uuid.UUID
    role: str
    email: str


@dataclass(frozen=True)
class ApiKeyContext:
    """Authenticated API key."""

    tenant_id: uuid.UUID
    user_id: uuid.UUID
    api_key_id: uuid.UUID
    scopes: frozenset[str]
    # Optional spend caps (wallet currency); None = no cap.
    daily_spend_cap: Decimal | None = None
    monthly_spend_cap: Decimal | None = None
    tenant_monthly_spend_cap: Decimal | None = None

    def has_scope(self, scope: str) -> bool:
        return scope in self.scopes
