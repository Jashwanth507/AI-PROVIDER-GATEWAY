import re
import uuid

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.auth.context import ApiKeyContext
from app.auth.dependencies import require_scope
from app.auth.scopes import Scope
from app.core.errors import GatewayError
from app.db.session import get_db
from app.routing.dependencies import get_routing_engine
from app.routing.engine import RoutingEngine
from app.schemas.chat import ChatCompletionAPIRequest, ChatCompletionAPIResponse
from app.services.chat_gateway import (
    handle_chat_completion,
    handle_chat_completion_stream,
)

router = APIRouter(prefix="/v1", tags=["gateway"])

_IDEMPOTENCY_KEY_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")


def _resolve_idempotency_key(request: Request) -> str:
    provided = request.headers.get("Idempotency-Key")
    if provided is None:
        return f"gw-{uuid.uuid4().hex}"
    if not _IDEMPOTENCY_KEY_PATTERN.fullmatch(provided):
        raise GatewayError(
            400,
            "Idempotency-Key must be 1-128 characters using letters, digits, '.', '_', ':' or '-'",
            code="invalid_idempotency_key",
            param="Idempotency-Key",
        )
    return provided


@router.post(
    "/chat/completions",
    response_model=ChatCompletionAPIResponse,
    summary="Unified OpenAI-compatible chat completion",
)
async def create_chat_completion(
    payload: ChatCompletionAPIRequest,
    request: Request,
    response: Response,
    context: ApiKeyContext = Depends(require_scope(Scope.GATEWAY_INVOKE.value)),
    db: Session = Depends(get_db),
    routing_engine: RoutingEngine = Depends(get_routing_engine),
) -> ChatCompletionAPIResponse | StreamingResponse:
    """Authenticate a developer API key, route the request and normalize the reply."""
    if payload.stream:
        streaming = await handle_chat_completion_stream(
            db=db,
            context=context,
            payload=payload,
            routing_engine=routing_engine,
            gateway_request_id=request.state.gateway_request_id,
            is_disconnected=request.is_disconnected,
        )
        return StreamingResponse(
            streaming.events,
            media_type="text/event-stream",
            headers=streaming.headers,
        )

    outcome = await handle_chat_completion(
        db=db,
        context=context,
        payload=payload,
        routing_engine=routing_engine,
        idempotency_key=_resolve_idempotency_key(request),
        gateway_request_id=request.state.gateway_request_id,
    )

    if outcome.upstream_request_id:
        response.headers["X-Upstream-Request-Id"] = outcome.upstream_request_id
    response.headers["X-Usage-Recorded"] = (
        "true" if outcome.usage_recorded else "false"
    )
    if outcome.spend_warning:
        response.headers["X-Spend-Warning"] = outcome.spend_warning

    # Low-balance tenant notification (best-effort; never fails the request).
    try:
        from app.core.config import settings as _settings
        from app.services import wallet as _ws2
        from app.services import webhooks as _webhooks
        from datetime import datetime, timezone

        _wallet = _ws2.get_wallet(db, context.tenant_id)
        if _wallet.balance - _wallet.reserved_balance < _settings.wallet_low_balance_threshold:
            _hour = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H")
            _webhooks.deliver_event(
                db,
                tenant_id=context.tenant_id,
                event_type="wallet.low_balance",
                data={
                    "available_balance": str(_wallet.balance - _wallet.reserved_balance),
                    "currency": _wallet.currency,
                    "threshold": str(_settings.wallet_low_balance_threshold),
                },
                dedup_key=f"low-balance:{context.tenant_id}:{_hour}",
            )
    except Exception:
        pass

    return outcome.response
