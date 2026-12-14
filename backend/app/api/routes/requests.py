"""Per-request inspection for API-key holders (tenant-scoped).

One gateway request id links the API request row, its usage record and
its wallet ledger entries (reservation/settlement/release share the same
reference). Other tenants' requests are indistinguishable from missing
ones (404). No prompts or secrets are stored or returned.
"""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.context import ApiKeyContext
from app.auth.dependencies import get_api_key_context
from app.db.session import get_db
from app.models import ApiRequest, Transaction, UsageRecord
from app.schemas.catalogue import MoneyOut

router = APIRouter(prefix="/v1", tags=["requests"])


class RequestInfoOut(BaseModel):
    request_id: str
    tenant_id: UUID
    api_key_id: UUID
    requested_model: str | None
    served_model: str | None
    provider_name: str | None
    status_code: int
    stream_status: str | None
    billing_status: str | None
    developer_charge: MoneyOut | None
    currency: str | None
    pricing_version: int | None
    latency_ms: int
    error_type: str | None
    upstream_request_id: str | None
    usage_complete: bool | None
    created_at: datetime


class UsageInfoOut(BaseModel):
    input_tokens: int
    output_tokens: int
    total_tokens: int
    cached_tokens: int | None = None
    total_cost: MoneyOut | None
    provider_total_cost: MoneyOut | None
    currency: str | None
    pricing_version: int | None
    usage_source: str = "provider"


class LedgerEntryOut(BaseModel):
    id: UUID
    transaction_type: str
    amount: MoneyOut
    status: str
    idempotency_key: str
    created_at: datetime


class RequestDetailOut(BaseModel):
    request: RequestInfoOut
    usage: UsageInfoOut | None
    ledger: list[LedgerEntryOut]


@router.get(
    "/requests/{request_id}",
    response_model=RequestDetailOut,
    summary="Inspect one of your requests by gateway request id",
)
def get_request_detail(
    request_id: str,
    context: ApiKeyContext = Depends(get_api_key_context),
    db: Session = Depends(get_db),
) -> RequestDetailOut:
    row = db.scalar(
        select(ApiRequest).where(
            ApiRequest.request_id == request_id,
            ApiRequest.tenant_id == context.tenant_id,
        )
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Request not found")

    usage_row = db.scalar(
        select(UsageRecord).where(
            UsageRecord.request_id == request_id,
            UsageRecord.tenant_id == context.tenant_id,
        )
    )
    ledger_rows = db.scalars(
        select(Transaction)
        .where(
            Transaction.tenant_id == context.tenant_id,
            Transaction.reference_id == request_id,
        )
        .order_by(Transaction.created_at.asc(), Transaction.id.asc())
    ).all()

    return RequestDetailOut(
        request=RequestInfoOut(
            request_id=row.request_id,
            tenant_id=row.tenant_id,
            api_key_id=row.api_key_id,
            requested_model=row.requested_model,
            served_model=row.served_model,
            provider_name=row.provider_name,
            status_code=row.status_code,
            stream_status=row.stream_status,
            billing_status=row.billing_status,
            developer_charge=row.developer_charge,
            currency=row.currency,
            pricing_version=row.pricing_version,
            latency_ms=row.latency_ms,
            error_type=row.error_type,
            upstream_request_id=row.upstream_request_id,
            usage_complete=row.usage_complete,
            created_at=row.created_at,
        ),
        usage=(
            UsageInfoOut(
                input_tokens=usage_row.input_tokens,
                output_tokens=usage_row.output_tokens,
                total_tokens=usage_row.total_tokens,
                total_cost=usage_row.total_cost,
                provider_total_cost=usage_row.provider_total_cost,
                currency=usage_row.currency,
                pricing_version=usage_row.pricing_version,
            )
            if usage_row is not None
            else None
        ),
        ledger=[
            LedgerEntryOut(
                id=entry.id,
                transaction_type=entry.transaction_type.value,
                amount=entry.amount,
                status=entry.status.value,
                idempotency_key=entry.idempotency_key,
                created_at=entry.created_at,
            )
            for entry in ledger_rows
        ],
    )
