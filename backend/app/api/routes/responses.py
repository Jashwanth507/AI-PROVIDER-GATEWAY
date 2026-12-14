"""OpenAI Responses API compatibility endpoint.

Translates Responses requests onto the existing chat gateway internals
(same auth, routing, reservation, metering and settlement). Unsupported
features (tools) are rejected before reservation, never silently dropped.
Streaming translates internal chat SSE chunks into Responses events.
"""

import json
import uuid

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth.context import ApiKeyContext
from app.auth.dependencies import require_scope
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

router = APIRouter(prefix="/v1", tags=["responses"])


class ResponsesRequest(BaseModel):
    model_config = {"extra": "ignore"}

    model: str = Field(min_length=1, max_length=128)
    input: str | list = Field(min_length=1)
    instructions: str | None = None
    max_output_tokens: int | None = Field(default=None, ge=1, le=32768)
    temperature: float | None = Field(default=None, ge=0, le=2)
    stream: bool = False
    tools: list | None = None


def _translate_input(payload: ResponsesRequest) -> list[ProviderMessage]:
    messages: list[ProviderMessage] = []
    if payload.instructions:
        messages.append(
            ProviderMessage(role="system", content=payload.instructions)
        )
    items = [payload.input] if isinstance(payload.input, str) else payload.input
    for item in items:
        if isinstance(item, str):
            messages.append(ProviderMessage(role="user", content=item))
            continue
        if not isinstance(item, dict):
            continue
        role = item.get("role") or "user"
        content = item.get("content")
        if isinstance(content, str):
            messages.append(ProviderMessage(role=role, content=content))
        elif isinstance(content, list):
            parts = []
            for part in content:
                if not isinstance(part, dict):
                    continue
                ptype = part.get("type")
                if ptype in ("input_text", "text") and part.get("text"):
                    parts.append(ChatContentPart(type="text", text=part["text"]))
                elif ptype in ("input_image", "image_url"):
                    url = part.get("image_url", {}).get("url") if isinstance(
                        part.get("image_url"), dict
                    ) else part.get("url")
                    if url:
                        parts.append(
                            ChatContentPart(
                                type="image_url", image_url={"url": url}
                            )
                        )
            if parts:
                messages.append(ProviderMessage(role=role, content=parts))
    return messages


def _to_chat_request(payload: ResponsesRequest) -> ChatCompletionAPIRequest:
    messages = _translate_input(payload)
    if not messages:
        raise GatewayError(
            400,
            "input must contain at least one message",
            code="invalid_request",
            param="input",
        )
    return ChatCompletionAPIRequest(
        model=payload.model,
        messages=messages,
        temperature=payload.temperature,
        max_completion_tokens=payload.max_output_tokens,
        stream=payload.stream,
    )


def _response_object(*, response_id: str, model: str, text: str, usage) -> dict:
    return {
        "id": response_id,
        "object": "response",
        "status": "completed",
        "model": model,
        "output": [
            {
                "id": f"msg_{response_id.removeprefix('resp_')}",
                "type": "message",
                "status": "completed",
                "role": "assistant",
                "content": [
                    {"type": "output_text", "text": text, "annotations": []}
                ],
            }
        ],
        "usage": (
            {
                "input_tokens": usage.prompt_tokens,
                "output_tokens": usage.completion_tokens,
                "total_tokens": usage.total_tokens,
            }
            if usage is not None
            else None
        ),
        "error": None,
    }


async def _translate_stream(events, *, response_id: str, model_fallback: str):
    started = False
    full_text: list[str] = []
    usage = None
    served_model = model_fallback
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
                "type": "response.failed",
                "response": {"id": response_id, "object": "response", "status": "failed", "model": served_model, "error": chunk["error"]},
            }))
            return
        if chunk.get("model"):
            served_model = chunk["model"]
        if chunk.get("usage"):
            usage = chunk["usage"]
        choices = chunk.get("choices") or []
        delta_text = ""
        for choice in choices:
            delta_text += (choice.get("delta") or {}).get("content") or ""
        if not started:
            started = True
            yield format_sse_data(json.dumps({
                "type": "response.created",
                "response": {"id": response_id, "object": "response", "status": "in_progress", "model": served_model, "output": []},
            }))
            yield format_sse_data(json.dumps({
                "type": "response.output_item.added",
                "output_index": 0,
                "item": {"id": f"msg_{response_id.removeprefix('resp_')}", "type": "message", "status": "in_progress", "role": "assistant", "content": []},
            }))
            yield format_sse_data(json.dumps({
                "type": "response.content_part.added",
                "item_id": f"msg_{response_id.removeprefix('resp_')}",
                "output_index": 0,
                "content_index": 0,
                "part": {"type": "output_text", "text": "", "annotations": []},
            }))
        if delta_text:
            full_text.append(delta_text)
            yield format_sse_data(json.dumps({
                "type": "response.output_text.delta",
                "item_id": f"msg_{response_id.removeprefix('resp_')}",
                "output_index": 0,
                "content_index": 0,
                "delta": delta_text,
            }))
    usage_obj = None
    if usage:
        usage_obj = type("U", (), {
            "prompt_tokens": usage.get("prompt_tokens", 0),
            "completion_tokens": usage.get("completion_tokens", 0),
            "total_tokens": usage.get("total_tokens", 0),
        })()
    yield format_sse_data(json.dumps({
        "type": "response.completed",
        "response": _response_object(
            response_id=response_id,
            model=served_model,
            text="".join(full_text),
            usage=usage_obj,
        ),
    }))


@router.post(
    "/responses",
    summary="OpenAI Responses API (translated onto the gateway chat pipeline)",
)
async def create_response(
    payload: ResponsesRequest,
    request: Request,
    response: Response,
    context: ApiKeyContext = Depends(require_scope(Scope.GATEWAY_INVOKE.value)),
    db: Session = Depends(get_db),
    routing_engine: RoutingEngine = Depends(get_routing_engine),
):
    if payload.tools:
        raise GatewayError(
            400,
            "Tool calling is not supported by this gateway",
            code="capability_not_supported",
            param="tools",
        )
    chat_request = _to_chat_request(payload)
    gateway_request_id = request.state.gateway_request_id
    response_id = f"resp_{gateway_request_id.removeprefix('gw_')}"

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
            _translate_stream(
                streaming.events,
                response_id=response_id,
                model_fallback=chat_request.model,
            ),
            media_type="text/event-stream",
            headers=streaming.headers,
        )

    from app.services.chat_gateway import handle_chat_completion as _handle

    outcome = await _handle(
        db=db,
        context=context,
        payload=chat_request,
        routing_engine=routing_engine,
        idempotency_key=(
            request.headers.get("Idempotency-Key")
            or f"gw-{uuid.uuid4().hex}"
        ),
        gateway_request_id=gateway_request_id,
    )
    if outcome.upstream_request_id:
        response.headers["X-Upstream-Request-Id"] = outcome.upstream_request_id
    response.headers["X-Usage-Recorded"] = (
        "true" if outcome.usage_recorded else "false"
    )
    text = outcome.response.choices[0].message.content if outcome.response.choices else ""
    return _response_object(
        response_id=response_id,
        model=outcome.response.model,
        text=text,
        usage=outcome.response.usage,
    )
