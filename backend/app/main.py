from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.logging_config import setup_logging
from app.db.init_db import init_database
from app.db.session import SessionLocal

settings = get_settings()
setup_logging(debug=settings.DEBUG)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings.ensure_directories()
    db = SessionLocal()
    try:
        init_database(db)
        logger.info("SentryAI database initialized successfully.")
    finally:
        db.close()
    yield


app = FastAPI(
    title="SentryAI Predictive Maintenance API",
    description="AI-Powered Hard Disk Drive (HDD) Predictive Maintenance & Failure Risk Platform",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health", tags=["Health"])
def health_check():
    return {"status": "healthy", "service": settings.APP_NAME, "environment": settings.APP_ENV}


app.include_router(api_router, prefix="/api/v1")
