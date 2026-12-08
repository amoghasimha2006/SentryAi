from fastapi import APIRouter

from app.api.v1 import (
    alerts,
    auth,
    dashboard,
    datasets,
    drives,
    models,
    predictions,
    recommendations,
    settings,
)

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(dashboard.router)
api_router.include_router(datasets.router)
api_router.include_router(models.router)
api_router.include_router(drives.router)
api_router.include_router(predictions.router)
api_router.include_router(alerts.router)
api_router.include_router(recommendations.router)
api_router.include_router(settings.router)
