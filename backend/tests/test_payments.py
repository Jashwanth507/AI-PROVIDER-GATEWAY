"""Wallet top-up payment tests (mocked Razorpay transport, signed webhooks).

No real financial transactions: the provider REST API is served by an
httpx MockTransport and webhook signatures are computed locally with the
test webhook secret, exactly as Razorpay does (HMAC-SHA256 over the raw
body). Live sandbox verification requires merchant credentials and is
pending (see docs/production-readiness-closure.md).
"""

import hashlib
import hmac
import json
import uuid
from decimal import Decimal

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.integrations.top_billing.dependency import get_top_billing_client  # noqa: F401
from app.main import app
from app.models import PaymentOrder, Transaction, TransactionType, User, UserRole, Wallet
from app.payments.dependencies import get_payment_adapter
from app.payments.razorpay import RazorpayAdapter
from tests.auth_helpers import auth_header, login, register

WEBHOOK_SECRET = "test-webhook-secret"
KEY_ID = "rzp_test_1234567890"
KEY_SECRET = "test-key-secret"


class RazorpayStub:
    def __init__(self) -> None:
        self.orders_created = 0
        self.fetched_status = "captured"

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/orders") and request.method == "POST":
            self.orders_created += 1
            body = json.loads(request.content.decode())
            return httpx.Response(
                200,
                json={
                    "id": f"order_test{self.orders_created}",
                    "amount": body["amount"],
                    "currency": body["currency"],
                    "status": "created",
                    "receipt": body.get("receipt"),
                },
            )
        if "/payments/" in request.url.path:
            payment_id = request.url.path.rsplit("/", 1)[-1]
            return httpx.Response(
                200,
                json={
                    "id": payment_id,
                    "order_id": "order_test1",
                    "amount": 10000,
                    "currency": "INR",
                    "status": self.fetched_status,
                },
            )
        return httpx.Response(404, json={"error": {"description": "not found"}})


@pytest.fixture()
def razorpay_stub():
    stub = RazorpayStub()
    adapter = RazorpayAdapter(
        key_id=KEY_ID,
        key_secret=KEY_SECRET,
        webhook_secret=WEBHOOK_SECRET,
        transport=httpx.MockTransport(stub.handler),
    )
    app.dependency_overrides[get_payment_adapter] = lambda: adapter
    try:
        yield stub
    finally:
        app.dependency_overrides.pop(get_payment_adapter, None)


def _dev_token(client: TestClient, email: str = "dev@example.com") -> str:
    assert register(client, email=email, tenant_name="Dev T").status_code == 201
    return login(client, email=email)


def _wallet(client: TestClient, db_session: Session, tenant_id=None) -> Wallet:
    stmt = select(Wallet)
    if tenant_id is not None:
        stmt = stmt.where(Wallet.tenant_id == tenant_id)
    wallet = db_session.scalar(stmt)
    db_session.refresh(wallet)
    return wallet


def _sign(body: bytes) -> str:
    return hmac.new(
        WEBHOOK_SECRET.encode(), body, hashlib.sha256
    ).hexdigest()


def _webhook_body(
    event: str,
    *,
    payment_id: str = "pay_test1",
    order_id: str = "order_test1",
    amount: int = 10000,
    currency: str = "INR",
    payment_status: str = "captured",
) -> bytes:
    payload = {
        "event": event,
        "payload": {
            "payment": {
                "entity": {
                    "id": payment_id,
                    "order_id": order_id,
                    "amount": amount,
                    "currency": currency,
                    "status": payment_status,
                }
            }
        },
    }
    return json.dumps(payload).encode()


def _post_webhook(client: TestClient, body: bytes, *, event_id: str, sign: bool = True):
    headers = {"x-razorpay-event-id": event_id}
    if sign:
        headers["x-razorpay-signature"] = _sign(body)
    return client.post("/v1/payments/webhook/razorpay", content=body, headers=headers)


def _create_topup(client: TestClient, token: str, amount: str = "100"):
    return client.post(
        "/v1/wallet/topups",
        json={"amount": amount},
        headers=auth_header(token),
    )


def test_topup_created_but_not_credited_until_webhook(
    client: TestClient, db_session: Session, razorpay_stub: RazorpayStub
) -> None:
    token = _dev_token(client)
    created = _create_topup(client, token)
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["provider_order_id"] == "order_test1"
    assert body["amount_minor"] == 10000
    assert body["amount"] == "100"
    assert body["key_id"] == KEY_ID
    assert "test-key-secret" not in created.text
    assert razorpay_stub.orders_created == 1

    wallet = _wallet(client, db_session)
    assert wallet.balance == Decimal("0")  # client-side creation never credits


def test_signed_captured_webhook_credits_exactly_once(
    client: TestClient, db_session: Session, razorpay_stub: RazorpayStub
) -> None:
    token = _dev_token(client)
    _create_topup(client, token)
    body = _webhook_body("payment.captured")

    first = _post_webhook(client, body, event_id="evt_1")
    assert first.status_code == 200, first.text
    assert first.json()["credited"] is True

    wallet = _wallet(client, db_session)
    assert wallet.balance == Decimal("100")

    duplicate = _post_webhook(client, body, event_id="evt_1")
    assert duplicate.status_code == 200
    assert duplicate.json()["status"] == "duplicate"
    assert duplicate.json()["credited"] is False

    db_session.expire_all()
    wallet = _wallet(client, db_session)
    assert wallet.balance == Decimal("100")
    credits = db_session.scalar(
        select(func.count()).select_from(Transaction).where(
            Transaction.transaction_type == TransactionType.CREDIT
        )
    )
    assert credits == 1
    order = db_session.scalar(select(PaymentOrder))
    assert order.status.value == "paid"
    assert order.provider_payment_id == "pay_test1"
    ledger_row = db_session.scalar(
        select(Transaction).where(
            Transaction.transaction_type == TransactionType.CREDIT
        )
    )
    assert ledger_row.idempotency_key == f"credit:payment:{order.id}"
    assert "dev@example.com" not in (ledger_row.description or "")


def test_invalid_signature_rejected_without_credit(
    client: TestClient, db_session: Session, razorpay_stub: RazorpayStub
) -> None:
    token = _dev_token(client)
    _create_topup(client, token)
    body = _webhook_body("payment.captured")

    response = _post_webhook(client, body, event_id="evt_bad", sign=False)
    # No signature header at all.
    assert response.status_code == 400

    forged = client.post(
        "/v1/payments/webhook/razorpay",
        content=body,
        headers={
            "x-razorpay-event-id": "evt_forged",
            "x-razorpay-signature": "0" * 64,
        },
    )
    assert forged.status_code == 400
    assert _wallet(client, db_session).balance == Decimal("0")


def test_amount_and_currency_mismatch_never_credit(
    client: TestClient, db_session: Session, razorpay_stub: RazorpayStub
) -> None:
    token = _dev_token(client)
    _create_topup(client, token)

    wrong_amount = _post_webhook(
        client, _webhook_body("payment.captured", amount=999),
        event_id="evt_amt",
    )
    assert wrong_amount.json()["status"] == "rejected_mismatch"
    assert _wallet(client, db_session).balance == Decimal("0")

    # Fresh order for the currency case (previous order now failed).
    second = _create_topup(client, token)
    assert second.status_code == 201, second.text
    wrong_currency = _post_webhook(
        client,
        _webhook_body(
            "payment.captured", currency="USD",
            order_id=second.json()["provider_order_id"],
        ),
        event_id="evt_cur",
    )
    assert wrong_currency.json()["status"] == "rejected_mismatch"
    assert _wallet(client, db_session).balance == Decimal("0")


def test_failed_then_captured_retry_credits_once(
    client: TestClient, db_session: Session, razorpay_stub: RazorpayStub
) -> None:
    token = _dev_token(client)
    _create_topup(client, token)

    failed = _post_webhook(
        client,
        _webhook_body("payment.failed", payment_status="failed"),
        event_id="evt_fail",
    )
    assert failed.json()["status"] == "failed_recorded"
    assert _wallet(client, db_session).balance == Decimal("0")

    # Same Razorpay order retried by the customer, then captured.
    captured = _post_webhook(
        client, _webhook_body("payment.captured", payment_id="pay_retry1"),
        event_id="evt_retry",
    )
    assert captured.json()["credited"] is True
    assert _wallet(client, db_session).balance == Decimal("100")


def test_refund_recorded_without_wallet_clawback(
    client: TestClient, db_session: Session, razorpay_stub: RazorpayStub
) -> None:
    token = _dev_token(client)
    _create_topup(client, token)
    _post_webhook(client, _webhook_body("payment.captured"), event_id="evt_cap")

    refund_body = json.dumps(
        {
            "event": "refund.processed",
            "payload": {
                "payment": {
                    "entity": {
                        "id": "pay_test1",
                        "order_id": "order_test1",
                        "amount": 10000,
                        "currency": "INR",
                        "status": "refunded",
                    }
                }
            },
        }
    ).encode()
    response = _post_webhook(client, refund_body, event_id="evt_refund")
    assert response.json()["status"] == "refund_recorded"
    assert response.json()["credited"] is False
    # No automatic debit: clawback is an audited admin decision.
    assert _wallet(client, db_session).balance == Decimal("100")
    order = db_session.scalar(select(PaymentOrder))
    assert order.status.value == "refunded"


def test_unconfigured_payments_fail_closed(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core.config import settings

    monkeypatch.setattr(settings, "razorpay_key_id", "")
    monkeypatch.setattr(settings, "razorpay_key_secret", type(
        settings.razorpay_key_secret
    )(""))
    app.dependency_overrides.pop(get_payment_adapter, None)
    token = _dev_token(client)
    response = _create_topup(client, token)
    assert response.status_code == 503
    assert "payment_not_configured" in response.text


def test_topup_history_is_tenant_scoped(
    client: TestClient, db_session: Session, razorpay_stub: RazorpayStub
) -> None:
    token_a = _dev_token(client, email="a@example.com")
    token_b = _dev_token(client, email="b@example.com")
    _create_topup(client, token_a)

    mine = client.get("/v1/wallet/topups", headers=auth_header(token_a))
    assert mine.status_code == 200
    assert len(mine.json()) == 1

    theirs = client.get("/v1/wallet/topups", headers=auth_header(token_b))
    assert theirs.status_code == 200
    assert theirs.json() == []


def test_end_to_end_topup_webhook_chat_settlement_analytics(
    client: TestClient, db_session: Session, razorpay_stub: RazorpayStub
) -> None:
    """Full flow on disposable SQLite: auth -> topup -> signed webhook
    credit -> API key -> chat reservation/settlement -> ledger -> analytics.
    Provider transports are mocked; no real money moves."""
    from app.integrations.top_billing.client import TopBillingClient
    from app.integrations.top_billing.dependency import get_top_billing_client
    from app.main import app as fastapi_app
    from app.services.pricing import configure_model_price
    from tests.factories import create_model, create_provider

    token = _dev_token(client, email="owner@example.com")
    created = _create_topup(client, token, amount="100")
    assert created.status_code == 201
    order_id = created.json()["provider_order_id"]

    webhook = _post_webhook(
        client,
        _webhook_body("payment.captured", order_id=order_id),
        event_id="evt_e2e_1",
    )
    assert webhook.json()["credited"] is True

    # API key + catalogue + price + mocked Top Billing transport.
    key_response = client.post(
        "/api-keys",
        json={"name": "e2e", "scopes": ["gateway:invoke"]},
        headers=auth_header(token),
    )
    assert key_response.status_code == 201, key_response.text
    raw_key = key_response.json()["api_key"]

    provider = create_provider(
        db_session, name="TB E2E", provider_type="top_billing"
    )
    model = create_model(db_session, provider, model_name="tb-model-a")
    db_session.commit()
    configure_model_price(
        db_session,
        model_id=model.id,
        input_price_per_million=Decimal("10"),
        output_price_per_million=Decimal("20"),
        provider_input_cost_per_million=Decimal("5"),
        provider_output_cost_per_million=Decimal("10"),
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-e2e",
                "object": "chat.completion",
                "created": 1700000000,
                "model": "tb-model-a",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "OK"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 12,
                    "completion_tokens": 5,
                    "total_tokens": 17,
                },
            },
            headers={"x-request-id": "tb_req_e2e"},
        )

    tb_client = TopBillingClient(
        api_key="tb_test_key_not_real",
        base_url="https://api.topbilling.in/v1",
        transport=httpx.MockTransport(handler),
    )
    fastapi_app.dependency_overrides[get_top_billing_client] = lambda: tb_client
    try:
        chat = client.post(
            "/v1/chat/completions",
            json={
                "model": "tb-model-a",
                "messages": [{"role": "user", "content": "Say OK."}],
                "max_completion_tokens": 16,
            },
            headers={"Authorization": f"Bearer {raw_key}"},
        )
        assert chat.status_code == 200, chat.text
    finally:
        fastapi_app.dependency_overrides.pop(get_top_billing_client, None)

    db_session.expire_all()
    wallet = db_session.scalar(select(Wallet))
    # 100 credited - 0.000220 settled (12*10 + 5*20 per 1e6), remainder released.
    assert wallet.balance == Decimal("99.999780")
    assert wallet.reserved_balance == Decimal("0")

    from app.models import Transaction as _Tx

    kinds = {
        row[0]
        for row in db_session.execute(
            select(_Tx.transaction_type)
        ).all()
    }
    assert {"credit", "reservation", "settlement", "release"} <= {
        kind.value for kind in kinds
    }

    admin_user = db_session.scalar(select(User).where(User.email == "owner@example.com"))
    admin_user.role = UserRole.SUPER_ADMIN
    db_session.commit()
    overview = client.get(
        "/admin/analytics/overview", headers=auth_header(token)
    )
    assert overview.status_code == 200
    data = overview.json()
    assert data["total_requests"] == 1
    assert data["successful_requests"] == 1
    assert data["total_tokens"] == 17
    charges = {row["currency"]: row["total"] for row in data["developer_charges_by_currency"]}
    assert charges == {"INR": "0.00022"}
    margins = {row["currency"]: row["total"] for row in data["margin_by_currency"]}
    assert margins == {"INR": "0.00011"}
