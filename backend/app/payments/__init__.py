"""Payment provider adapters (hosted-checkout top-ups).

Adapters are deliberately thin transports: order creation, payment fetch
and webhook signature verification. Wallet crediting lives in
`app.services.payments` so providers can be added/replaced without
touching billing logic. Credentials come only from settings/env.
"""

from app.payments.base import (
    CreatedOrder,
    FetchedPayment,
    PaymentAdapter,
    PaymentAdapterError,
    PaymentNotConfiguredError,
)
from app.payments.razorpay import RazorpayAdapter

__all__ = [
    "CreatedOrder",
    "FetchedPayment",
    "PaymentAdapter",
    "PaymentAdapterError",
    "PaymentNotConfiguredError",
    "RazorpayAdapter",
]
