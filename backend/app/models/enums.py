from enum import StrEnum

from sqlalchemy import Enum as SAEnum


class TenantStatus(StrEnum):
    ACTIVE = "active"
    SUSPENDED = "suspended"
    CLOSED = "closed"


class UserRole(StrEnum):
    SUPER_ADMIN = "super_admin"
    TENANT_ADMIN = "tenant_admin"
    DEVELOPER = "developer"


class UserStatus(StrEnum):
    ACTIVE = "active"
    INVITED = "invited"
    DISABLED = "disabled"


class ProviderStatus(StrEnum):
    ACTIVE = "active"
    DEGRADED = "degraded"
    DISABLED = "disabled"


class RoutingStrategy(StrEnum):
    EXPLICIT = "explicit"
    PRIORITY = "priority"
    CHEAPEST = "cheapest"
    FALLBACK = "fallback"


class WalletStatus(StrEnum):
    ACTIVE = "active"
    SUSPENDED = "suspended"
    CLOSED = "closed"


class TransactionType(StrEnum):
    CREDIT = "credit"
    DEBIT = "debit"
    RESERVATION = "reservation"
    SETTLEMENT = "settlement"
    REFUND = "refund"
    RELEASE = "release"


class TransactionStatus(StrEnum):
    PENDING = "pending"
    COMPLETED = "completed"
    FAILED = "failed"


class PaymentStatus(StrEnum):
    CREATED = "created"
    PENDING = "pending"
    PAID = "paid"
    FAILED = "failed"
    CANCELLED = "cancelled"
    EXPIRED = "expired"
    REFUNDED = "refunded"


def enum_type(enum_cls: type[StrEnum], name: str) -> SAEnum:
    """Portable enum column: VARCHAR + CHECK constraint instead of a native type.

    Native PostgreSQL enums are awkward to evolve in migrations, so values are
    stored as strings and validated by both SQLAlchemy and the database.
    """
    return SAEnum(
        enum_cls,
        name=name,
        native_enum=False,
        length=32,
        values_callable=lambda enum: [member.value for member in enum],
        validate_strings=True,
        create_constraint=True,
    )
