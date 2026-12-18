import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.router import api_router
from app.core.config import settings, validate_startup_config
from app.core.errors import (
    GatewayError,
    api_http_exception_handler,
    gateway_error_handler,
    validation_error_handler,
)
from app.core.logging import configure_logging
from app.core.middleware import (
    RateLimitMiddleware,
    RequestBodyLimitMiddleware,
    RequestContextMiddleware,
    SecurityHeadersMiddleware,
    UnhandledExceptionMiddleware,
)
from app.db.session import dispose_engine
from app.integrations.top_billing.dependency import close_top_billing_client

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    from app.core import log_context

    log_context.service_var.set(settings.app_name)
    log_context.environment_var.set(settings.app_env)
    configure_logging(settings.log_level, settings.log_format)
    logger.info(
        "Starting %s v%s (%s)",
        settings.app_name,
        settings.app_version,
        settings.app_env,
    )
    for level_name, message in validate_startup_config(settings):
        getattr(logger, level_name.lower(), logger.warning)(message)
    if settings.app_env.strip().lower() == "production":
        # Fail closed in production on critical misconfiguration instead of
        # silently starting with insecure defaults.
        critical_prefixes = (
            "JWT_SECRET is not configured",
            "JWT_SECRET must be at least 32 characters",
            "Database is not configured",
            "CORS_ORIGINS contains '*' in production",
            "TB_API_KEY is not configured",
        )
        critical = [
            message
            for _level, message in validate_startup_config(settings)
            if message.startswith(critical_prefixes)
        ]
        if critical:
            raise RuntimeError(
                "Production startup blocked by invalid configuration: "
                + "; ".join(critical)
            )
    yield
    await close_top_billing_client()
    dispose_engine()
    logger.info("Shutting down %s", settings.app_name)


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="Unified, OpenAI-compatible gateway for multiple AI providers.",
        lifespan=lifespan,
    )

    app.add_exception_handler(GatewayError, gateway_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_exception_handler(StarletteHTTPException, api_http_exception_handler)

    @app.get("/", include_in_schema=False)
    def root() -> dict:
        return {"service": "ai-gateway", "status": "ok", "docs": "/docs"}

    # Added first so CORS remains the outermost middleware (headers on errors).
    # Innermost: unhandled exceptions become JSON 500s that still pass back
    # through CORS (otherwise browsers report them as network errors).
    app.add_middleware(UnhandledExceptionMiddleware)
    app.add_middleware(
        RequestBodyLimitMiddleware,
        max_bytes=settings.max_request_body_bytes,
    )
    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(RateLimitMiddleware)

    origins = settings.cors_origin_list
    allow_all_origins = "*" in origins
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_origin_regex=settings.cors_origin_regex.strip() or None,
        # Wildcard origins and credentials are incompatible per the CORS spec.
        allow_credentials=not allow_all_origins,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "x-api-key", "x-request-id"],
        # Without expose_headers the browser hides custom response headers
        # from cross-origin JS (request id for error toasts, retry-after,
        # rate-limit and spend-warning headers).
        expose_headers=[
            "x-request-id",
            "x-gateway-request-id",
            "retry-after",
            "x-ratelimit-limit",
            "x-ratelimit-remaining",
            "x-spend-warning",
        ],
    )
    # Outermost: security headers land on every response incl. errors/429s.
    app.add_middleware(SecurityHeadersMiddleware)

    app.include_router(api_router)
    return app


app = create_app()
