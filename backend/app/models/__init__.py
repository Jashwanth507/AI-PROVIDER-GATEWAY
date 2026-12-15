"""SQLAlchemy models.

Importing this package registers every model on ``Base.metadata``, which is
what Alembic and the test schema fixture rely on.
"""

from app.models.api_key import ApiKey
from app.models.api_request import ApiRequest
from app.models.audit_log import AuditLog
from app.models.enums import (
    PaymentStatus,
    ProviderStatus,
    RoutingStrategy,
    TenantStatus,
    TransactionStatus,
    TransactionType,
    UserRole,
    UserStatus,
    WalletStatus,
)
from app.models.model import Model
from app.models.model_price import ModelPrice
from app.models.payment import PaymentOrder, PaymentWebhookEvent
from app.models.provider import Provider
from app.models.refresh_token import RefreshToken
from app.models.routing_rule import RoutingRule
from app.models.routing_config import RoutingConfig
from app.models.tenant import Tenant
from app.models.transaction import Transaction
from app.models.usage_record import UsageRecord
from app.models.user import User
from app.models.wallet import Wallet
from app.models.webhook import TenantWebhook, WebhookDelivery

__all__ = [
    "ApiKey",
    "ApiRequest",
    "AuditLog",
    "Model",
    "ModelPrice",
    "PaymentOrder",
    "PaymentStatus",
    "PaymentWebhookEvent",
    "Provider",
    "ProviderStatus",
    "RefreshToken",
    "RoutingRule",
    "RoutingConfig",
    "RoutingStrategy",
    "Tenant",
    "TenantStatus",
    "TenantWebhook",
    "Transaction",
    "TransactionStatus",
    "TransactionType",
    "UsageRecord",
    "User",
    "UserRole",
    "UserStatus",
    "Wallet",
    "WalletStatus",
    "WebhookDelivery",
]
