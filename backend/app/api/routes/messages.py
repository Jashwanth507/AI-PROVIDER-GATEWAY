"""Anthropic-compatible Messages API endpoint.

Accepts Anthropic-shaped requests (including `x-api-key` auth used by the
official Anthropic SDKs and Claude Code) and runs them through the same
gateway pipeline (routing, reservation, metering, settlement). Errors use
the Anthropic error shape with a top-level `request_id`.
"""

import json
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth.context import ApiKeyContext
from app.auth.dependencies import bearer_scheme, get_api_key_context
from app.auth.scopes import Scope
from app.core.errors import GatewayError
from app.core.sse import format_sse_data
from app.db.session import get_db
from app.providers.base import ChatContentPart, ProviderMessage
from app.routing.dependencies import get_routing_engine
from app.routing.engine import RoutingEngine
from app.schemas.chat import ChatCompletionAPIRequest
from app.services.chat_gateway import (
    handle_chat_completion,
    handle_chat_completion_stream,
)

router = APIRouter(prefix="/v1", tags=["messages"])


class MessagesRequest(BaseModel):
    model_config = {"extra": "ignore"}

    model: str = Field(min_length=1, max_length=128)
    messages: list = Field(min_length=1)
    system: str | list | None = None
    max_tokens: int = Field(ge=1, le=32768)
    temperature: float | None = Field(default=None, ge=0, le=2)
    stream: bool = False
    tools: list | None = None


async def _messages_context(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> ApiKeyContext:
    raw = request.headers.get("x-api-key") or (
        credentials.credentials if credentials else None
    )
    synthetic = HTTPAuthorizationCredentials(
        scheme="Bearer", credentials=raw or ""
    )
    context = get_api_key_context(synthetic, db)
    if not context.has_scope(Scope.GATEWAY_INVOKE.value):
        raise HTTPException(status_code=403, detail="API key is missing required scope: gateway:invoke")
    return context


def _anthropic_error(status_code: int, message: str, error_type: str, request_id: str | None) -> JSONResponse:
    body = {"type": "error", "error": {"type": error_type, "message": message}}
    if request_id:
        body["request_id"] = request_id
    return JSONResponse(status_code=status_code, content=body)


def _translate_content(content) -> str | list[ChatContentPart]:
    if isinstance(content, str):
        return content
    parts: list[ChatContentPart] = []
    if not isinstance(content, list):
        return str(content or "")
    for block in content:
        if not isinstance(block, dict):
            continue
        btype = block.get("type")
        if btype == "text" and block.get("text"):
            parts.append(ChatContentPart(type="text", text=block["text"]))
        elif btype == "image":
            source = block.get("source") or {}
            if source.get("type") == "url" and source.get("url"):
                parts.append(ChatContentPart(type="image_url", image_url={"url": source["url"]}))
            elif source.get("type") == "base64" and source.get("data"):
                media_type = source.get("media_type") or "image/png"
                parts.append(ChatContentPart(
                    type="image_url",
                    image_url={"url": f"data:{media_type};base64,{source['data']}"},
                ))
    return parts or ""


def _to_chat_request(payload: MessagesRequest) -> ChatCompletionAPIRequest:
    messages: list[ProviderMessage] = []
    if payload.system:
        if isinstance(payload.system, str):
            messages.append(ProviderMessage(role="system", content=payload.system))
        else:
            text = "".join(
                str(b.get("text", "")) for b in payload.system if isinstance(b, dict)
            )
            if text:
                messages.append(ProviderMessage(role="system", content=text))
    for item in payload.messages:
        if not isinstance(item, dict):
            continue
        role = item.get("role") or "user"
        if role not in ("user", "assistant"):
            role = "user"
        messages.append(
            ProviderMessage(role=role, content=_translate_content(item.get("content", "")))
        )
    if not messages:
        raise GatewayError(400, "messages must contain at least one message", code="invalid_request", param="messages")
    return ChatCompletionAPIRequest(
        model=payload.model,
        messages=messages,
        temperature=payload.temperature,
        max_completion_tokens=payload.max_tokens,
        stream=payload.stream,
    )


def _stop_reason(finish: str | None) -> str:
    return {"stop": "end_turn", "length": "max_tokens", "tool_calls": "tool_use"}.get(finish or "", "end_turn")


def _message_object(*, message_id: str, model: str, text: str, usage, finish_reason: str | None) -> dict:
    return {
        "id": message_id,
        "type": "message",
        "role": "assistant",
        "model": model,
        "content": [{"type": "text", "text": text}],
        "stop_reason": _stop_reason(finish_reason),
        "stop_sequence": None,
        "usage": {
            "input_tokens": usage.prompt_tokens if usage else 0,
            "output_tokens": usage.completion_tokens if usage else 0,
        },
    }


async def _translate_stream(events, *, message_id: str, model_fallback: str):
    started = False
    block_open = False
    served_model = model_fallback
    usage = None
    async for line in events:
        if not line.startswith("data:"):
            continue
        data = line[len("data:"):].strip()
        if data == "[DONE]":
            break
        try:
            chunk = json.loads(data)
        except ValueError:
            continue
        if isinstance(chunk, dict) and chunk.get("error"):
            yield format_sse_data(json.dumps({
                "type": "error",
                "error": {"type": "api_error", "message": chunk["error"].get("message", "stream failed")},
            }))
            return
        if chunk.get("model"):
            served_model = chunk["model"]
        if chunk.get("usage"):
            usage = chunk["usage"]
        choices = chunk.get("choices") or []
        delta_text = ""
        finish_reason = None
        for choice in choices:
            delta_text += (choice.get("delta") or {}).get("content") or ""
            finish_reason = choice.get("finish_reason") or finish_reason
        if not started:
            started = True
            yield format_sse_data(json.dumps({
                "type": "message_start",
                "message": {
                    "id": message_id, "type": "message", "role": "assistant",
                    "model": served_model, "content": [], "stop_reason": None,
                    "stop_sequence": None,
                    "usage": {"input_tokens": 0, "output_tokens": 0},
                },
            }))
        if delta_text and not block_open:
            block_open = True
            yield format_sse_data(json.dumps({
                "type": "content_block_start", "index": 0,
                "content_block": {"type": "text", "text": ""},
            }))
        if delta_text:
            yield format_sse_data(json.dumps({
                "type": "content_block_delta", "index": 0,
                "delta": {"type": "text_delta", "text": delta_text},
            }))
        if finish_reason and block_open:
            yield format_sse_data(json.dumps({"type": "content_block_stop", "index": 0}))
            block_open = False
            yield format_sse_data(json.dumps({
                "type": "message_delta",
                "delta": {"stop_reason": _stop_reason(finish_reason), "stop_sequence": None},
                "usage": {
                    "input_tokens": (usage or {}).get("prompt_tokens", 0),
                    "output_tokens": (usage or {}).get("completion_tokens", 0),
                },
            }))
    if block_open:
        yield format_sse_data(json.dumps({"type": "content_block_stop", "index": 0}))
    yield format_sse_data(json.dumps({"type": "message_stop"}))


@router.post(
    "/messages",
    summary="Anthropic-compatible Messages API (translated onto the gateway pipeline)",
)
async def create_message(
    payload: MessagesRequest,
    request: Request,
    context: ApiKeyContext = Depends(_messages_context),
    db: Session = Depends(get_db),
    routing_engine: RoutingEngine = Depends(get_routing_engine),
):
    gateway_request_id = request.state.gateway_request_id
    message_id = f"msg_{gateway_request_id.removeprefix('gw_')}"
    try:
        if payload.tools:
            raise GatewayError(
                400,
                "Tool calling is not supported by this gateway",
                code="capability_not_supported",
                param="tools",
            )
        chat_request = _to_chat_request(payload)
        if payload.stream:
            streaming = await handle_chat_completion_stream(
                db=db,
                context=context,
                payload=chat_request,
                routing_engine=routing_engine,
                gateway_request_id=gateway_request_id,
                is_disconnected=request.is_disconnected,
            )
            return StreamingResponse(
                _translate_stream(streaming.events, message_id=message_id, model_fallback=chat_request.model),
                media_type="text/event-stream",
                headers=streaming.headers,
            )
        outcome = await handle_chat_completion(
            db=db,
            context=context,
            payload=chat_request,
            routing_engine=routing_engine,
            idempotency_key=request.headers.get("Idempotency-Key") or f"gw-{uuid.uuid4().hex}",
            gateway_request_id=gateway_request_id,
        )
    except GatewayError as exc:
        error_type = {
            401: "authentication_error",
            402: "billing_error",
            403: "permission_error",
            404: "not_found_error",
        }.get(exc.status_code, "invalid_request_error" if exc.status_code < 500 else "api_error")
        return _anthropic_error(exc.status_code, exc.message, error_type, gateway_request_id)
    text = outcome.response.choices[0].message.content if outcome.response.choices else ""
    finish = outcome.response.choices[0].finish_reason if outcome.response.choices else None
    return _message_object(
        message_id=message_id,
        model=outcome.response.model,
        text=text,
        usage=outcome.response.usage,
        finish_reason=finish,
    )
