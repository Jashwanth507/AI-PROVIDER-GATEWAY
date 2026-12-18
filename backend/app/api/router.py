from fastapi import APIRouter

from app.api.routes import (
    admin,
    analytics,
    api_keys,
    auth,
    chat,
    health,
    messages,
    metrics,
    models,
    operations,
    payments,
    reconciliation,
    requests,
    responses,
    usage,
    wallet,
    webhooks,
)

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(admin.admin_router)
api_router.include_router(api_keys.router)
api_router.include_router(chat.router)
api_router.include_router(models.public_router)
api_router.include_router(models.admin_router)
api_router.include_router(wallet.public_router)
api_router.include_router(wallet.admin_router)
api_router.include_router(reconciliation.admin_router)
api_router.include_router(analytics.admin_router)
api_router.include_router(operations.admin_router)
api_router.include_router(operations.alerts_router)
api_router.include_router(metrics.router)
api_router.include_router(payments.public_router)
api_router.include_router(payments.admin_router)
api_router.include_router(webhooks.router)
api_router.include_router(requests.router)
api_router.include_router(responses.router)
api_router.include_router(messages.router)
api_router.include_router(usage.router)
