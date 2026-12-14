"""Prometheus-compatible metrics endpoint (operational metrics only).

Access: `X-Metrics-Token` / bearer token matching `METRICS_TOKEN` when
configured; otherwise a super-admin JWT is required. The payload contains
aggregate counts and breaker/pool gauges only — no tenant ids, API keys,
request ids, secrets, or financial amounts.
"""

import secrets

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import PlainTextResponse
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.auth.dependencies import get_current_user
from app.core.config import settings
from app.db.session import get_db
from app.models.enums import UserRole
from app.services import metrics as metrics_service

router = APIRouter(tags=["observability"])


def _bearer(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    scheme, _, credential = header.partition(" ")
    if scheme.lower() == "bearer" and credential:
        return credential
    return None


@router.get(
    "/metrics",
    summary="Prometheus exposition (token or super-admin required)",
)
def prometheus_metrics(
    request: Request,
    db: Session = Depends(get_db),
) -> PlainTextResponse:
    configured_token = settings.metrics_token.get_secret_value()
    provided = request.headers.get("x-metrics-token") or _bearer(request)
    if configured_token:
        if not provided or not secrets.compare_digest(provided, configured_token):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Metrics token required",
            )
    else:
        # No scraper token configured: require a super-admin JWT.
        credentials = None
        auth_header = request.headers.get("authorization")
        if auth_header:
            from fastapi.security import HTTPAuthorizationCredentials

            scheme, _, credential = auth_header.partition(" ")
            if credential:
                credentials = HTTPAuthorizationCredentials(
                    scheme=scheme or "Bearer", credentials=credential
                )
        context = get_current_user(credentials, db)  # raises 401 when invalid
        if context.role != UserRole.SUPER_ADMIN.value:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Super administrator access required",
            )

    try:
        text = metrics_service.build_metrics_text(db)
    except SQLAlchemyError:
        text = "# HELP gateway_db_up 1 when the database answered during this scrape\n# TYPE gateway_db_up gauge\ngateway_db_up 0\n"
        return PlainTextResponse(text, media_type="text/plain", status_code=503)
    return PlainTextResponse(text, media_type="text/plain; version=0.0.4")
