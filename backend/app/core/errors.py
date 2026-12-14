"""OpenAI-compatible gateway errors and FastAPI exception handlers."""

from __future__ import annotations

from typing import Any

from fastapi import Request
from fastapi.exception_handlers import (
    http_exception_handler as default_http_exception_handler,
)
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException


class GatewayError(Exception):
    """An error that is safe to render to an API client."""

    def __init__(
        self,
        status_code: int,
        message: str,
        *,
        error_type: str = "invalid_request_error",
        code: str | None = None,
        param: str | None = None,
        headers: dict[str, str] | None = None,
        upstream_request_id: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message
        self.error_type = error_type
        self.code = code
        self.param = param
        self.headers = headers
        self.upstream_request_id = upstream_request_id


def openai_error_body(
    message: str,
    error_type: str = "invalid_request_error",
    code: str | None = None,
    param: str | None = None,
    request_id: str | None = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "error": {
            "message": message,
            "type": error_type,
            "param": param,
            "code": code,
        }
    }
    if request_id:
        body["request_id"] = request_id
    return body


async def gateway_error_handler(
    _request: Request, exc: GatewayError
) -> JSONResponse:
    headers = dict(exc.headers or {})
    if exc.upstream_request_id:
        headers.setdefault("X-Upstream-Request-Id", exc.upstream_request_id)

    return JSONResponse(
        status_code=exc.status_code,
        content=openai_error_body(
            exc.message,
            exc.error_type,
            exc.code,
            exc.param,
            request_id=getattr(_request.state, "gateway_request_id", None),
        ),
        headers=headers,
    )


async def validation_error_handler(
    _request: Request, exc: RequestValidationError
) -> JSONResponse:
    errors = exc.errors()
    first = errors[0] if errors else {}
    location = first.get("loc", ())
    param = ".".join(str(part) for part in location if part != "body") or None
    message = first.get("msg", "Invalid request")

    return JSONResponse(
        status_code=422,
        content=openai_error_body(
            message,
            error_type="invalid_request_error",
            code="invalid_request",
            param=param,
            request_id=getattr(_request.state, "gateway_request_id", None),
        ),
    )


async def api_http_exception_handler(
    request: Request, exc: StarletteHTTPException
) -> JSONResponse:
    """Use the OpenAI error shape for /v1 routes; keep other routes unchanged."""
    if not request.url.path.startswith("/v1/") and request.url.path != "/v1":
        return await default_http_exception_handler(request, exc)

    code = {
        401: "invalid_api_key",
        403: "insufficient_scope",
        404: "not_found",
        413: "request_too_large",
    }.get(exc.status_code)
    error_type = "server_error" if exc.status_code >= 500 else "invalid_request_error"

    return JSONResponse(
        status_code=exc.status_code,
        content=openai_error_body(
            str(exc.detail),
            error_type=error_type,
            code=code,
            request_id=getattr(request.state, "gateway_request_id", None),
        ),
        headers=dict(exc.headers or {}),
    )
