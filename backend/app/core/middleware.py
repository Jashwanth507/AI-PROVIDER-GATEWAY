"""HTTP middleware: gateway request correlation and body-size limits."""

import logging
import uuid

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.core import log_context
from app.core.config import settings
from app.core.errors import openai_error_body
from app.core.rate_limit import check_rate, identity_for, limiter, record_rejection


logger = logging.getLogger(__name__)


class UnhandledExceptionMiddleware(BaseHTTPMiddleware):
    """Turn an unhandled exception into a JSON 500 *inside* the CORS layer.

    Starlette renders unhandled exceptions in ServerErrorMiddleware, which sits
    outside every user middleware, so those 500s carried no CORS headers. A
    browser then hides the response entirely and the UI can only report a
    generic "Failed to fetch" / network error. Catching here keeps the CORS,
    request-id and security headers on the response and never leaks the
    exception text or traceback to the client.
    """

    async def dispatch(self, request: Request, call_next) -> Response:
        try:
            return await call_next(request)
        except Exception:
            request_id = getattr(request.state, "gateway_request_id", None)
            logger.exception(
                "Unhandled error on %s %s", request.method, request.url.path
            )
            return JSONResponse(
                status_code=500,
                content=openai_error_body(
                    "Internal server error. Please retry; quote the request id "
                    "if the problem persists.",
                    "server_error",
                    "internal_error",
                    request_id=request_id,
                ),
            )


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Assign a gateway request id and return it on every response."""

    async def dispatch(self, request: Request, call_next) -> Response:
        gateway_request_id = f"gw_{uuid.uuid4().hex}"
        request.state.gateway_request_id = gateway_request_id
        token = log_context.request_id_var.set(gateway_request_id)
        ip_token = log_context.client_ip_var.set(
            request.client.host if request.client else None
        )
        fwd_token = log_context.forwarded_for_var.set(
            request.headers.get("x-forwarded-for")
        )
        try:
            response = await call_next(request)
        finally:
            log_context.request_id_var.reset(token)
            log_context.client_ip_var.reset(ip_token)
            log_context.forwarded_for_var.reset(fwd_token)
        response.headers["X-Gateway-Request-Id"] = gateway_request_id
        response.headers.setdefault("X-Request-Id", gateway_request_id)
        return response


class RequestBodyLimitMiddleware(BaseHTTPMiddleware):
    """Reject oversized JSON bodies on the public API before parsing them."""

    def __init__(
        self, app, *, max_bytes: int, path_prefix: str = "/v1/"
    ) -> None:
        super().__init__(app)
        self.max_bytes = max_bytes
        self.path_prefix = path_prefix

    async def dispatch(self, request: Request, call_next) -> Response:
        if request.method in {"POST", "PUT", "PATCH"} and request.url.path.startswith(
            self.path_prefix
        ):
            content_length = request.headers.get("content-length")
            if content_length is not None:
                try:
                    too_large = int(content_length) > self.max_bytes
                except ValueError:
                    too_large = True

                if too_large:
                    return JSONResponse(
                        status_code=413,
                        content=openai_error_body(
                            "Request body is too large",
                            code="request_too_large",
                        ),
                    )

        return await call_next(request)


_EXEMPT_PREFIXES = ("/health", "/metrics", "/docs", "/redoc", "/openapi.json")


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Per-process fixed-window limiting by API key, user, or IP.

    Counts each request once at entry (streaming bodies are unaffected).
    Auth endpoints use a stricter per-IP bucket. Health/metrics/docs are
    exempt (probes and scrapers must not be throttled into false alarms).
    Limits are read from settings per request so operators/tests can tune
    them without restarting; a limit <= 0 disables that dimension.
    """

    async def dispatch(self, request: Request, call_next) -> Response:
        path = request.url.path
        if (
            not settings.rate_limit_enabled
            or path.startswith(_EXEMPT_PREFIXES)
            or path.startswith("/v1/payments/webhook")
        ):
            return await call_next(request)

        client_ip = request.client.host if request.client else "unknown"
        checks: list[tuple[str, str, int]] = []
        if path.startswith("/auth/"):
            checks.append(("auth_ip", client_ip, settings.rate_limit_auth_per_minute))
        dimension, identity = identity_for(
            request.headers.get("authorization"), client_ip
        )
        limit = {
            "key": settings.rate_limit_per_key_per_minute,
            "user": settings.rate_limit_per_user_per_minute,
            "ip": settings.rate_limit_per_ip_per_minute,
        }[dimension]
        checks.append((dimension, identity, limit))

        primary_limit = checks[0][2]
        primary_remaining = primary_limit
        for dim, ident, dim_limit in checks:
            if dim_limit <= 0:
                continue
            try:
                allowed, retry_after, remaining = await check_rate(
                    dim, ident, dim_limit
                )
            except Exception:
                # Rate-limit store unavailable: auth endpoints and an
                # explicit "closed" policy fail closed; everything else
                # degrades open (documented policy) so a Redis outage
                # cannot take the gateway down with it.
                fail_closed = (
                    path.startswith("/auth/")
                    or settings.rate_limit_store_failure_policy.strip().lower()
                    == "closed"
                )
                if fail_closed:
                    record_rejection(dim)
                    return JSONResponse(
                        status_code=429,
                        content=openai_error_body(
                            "Rate limit exceeded; retry later",
                            code="rate_limited",
                        ),
                        headers={"Retry-After": "30"},
                    )
                continue
            if dim == checks[0][0] and dim == dimension:
                primary_remaining = remaining
            if not allowed:
                record_rejection(dim)
                return JSONResponse(
                    status_code=429,
                    content=openai_error_body(
                        "Rate limit exceeded; retry later",
                        code="rate_limited",
                    ),
                    headers={"Retry-After": str(retry_after)},
                )

        response = await call_next(request)
        if primary_limit > 0:
            response.headers["X-RateLimit-Limit"] = str(primary_limit)
            response.headers["X-RateLimit-Remaining"] = str(primary_remaining)
        return response


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Baseline response headers; HSTS only when explicitly enabled."""

    async def dispatch(self, request: Request, call_next) -> Response:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("X-Frame-Options", "DENY")
        path = request.url.path
        if not path.startswith(("/docs", "/redoc", "/openapi.json")):
            response.headers.setdefault(
                "Content-Security-Policy",
                "default-src 'none'; frame-ancestors 'none'; base-uri 'none'",
            )
        if path.startswith("/admin/"):
            response.headers.setdefault("Cache-Control", "no-store")
        forwarded_proto = request.headers.get("x-forwarded-proto", "")
        if settings.security_hsts_enabled and (
            request.url.scheme == "https" or forwarded_proto == "https"
        ):
            response.headers.setdefault(
                "Strict-Transport-Security",
                "max-age=31536000; includeSubDomains",
            )
        return response
