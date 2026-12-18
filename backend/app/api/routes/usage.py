"""Developer usage summary for the caller's own tenant.

JWT-authenticated (dashboard session). The tenant always comes from the
database user record, never from the request, so a user can only ever see
their own workspace. Provider costs and margins are not exposed.
"""

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.auth.context import UserContext
from app.auth.dependencies import get_current_user
from app.db.session import get_db
from app.schemas.analytics import TenantUsageSummaryOut
from app.services import analytics as analytics_service

router = APIRouter(prefix="/usage", tags=["usage"])


@router.get(
    "/summary",
    response_model=TenantUsageSummaryOut,
    summary="Requests, tokens, charges, models, daily trend and recent requests for your workspace",
)
def usage_summary(
    days: int = Query(default=30, ge=1, le=90),
    context: UserContext = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TenantUsageSummaryOut:
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=days)
    data = analytics_service.tenant_usage_summary(
        db, tenant_id=context.tenant_id, start=start, end=end
    )
    return TenantUsageSummaryOut(**data)
