"""FastAPI dependency for the configured payment adapter."""

from app.payments.base import PaymentAdapter
from app.payments.razorpay import RazorpayAdapter


def get_payment_adapter() -> PaymentAdapter:
    """Razorpay is the configured provider for this deployment (INR
    prepaid wallets, hosted checkout, signed webhooks). The service layer
    depends only on the PaymentAdapter protocol, so another provider can
    be substituted here without touching wallet code."""
    return RazorpayAdapter()
