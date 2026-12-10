from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routers import (
    auth,
    examinations,
    lecturer_dashboard,
    lecturer_exams,
    lecturer_monitoring,
    lecturer_questions,
    lecturer_results,
    lecturer_settings,
    monitor_ws,
    students,
    violations,
)
from app.core.config import settings
from app.core.ratelimit import RateLimitMiddleware
from app.core.security import utcnow

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("mmust-cbt")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("MMUST CBT API starting (environment=%s)", settings.environment)
    from app.core.security import _init_lecturer_password_hash
    _init_lecturer_password_hash()
    if settings.is_production:
        if len(settings.secret_key) < 32 or settings.secret_key.startswith("dev-"):
            raise RuntimeError("SECRET_KEY must be a long random value in production")
        if settings.database_url.startswith("sqlite"):
            raise RuntimeError("DATABASE_URL must point to PostgreSQL in production")
        if not settings.cors_origin_list or "*" in settings.cors_origin_list:
            raise RuntimeError("CORS_ORIGINS must list explicit frontend origins in production")
    yield
    logger.info("MMUST CBT API stopped")


app = FastAPI(
    title="MMUST CBT API",
    description=(
        "Computer-Based Examination platform for Masinde Muliro University of Science "
        "and Technology, School of Computing and Informatics."
    ),
    version="1.0.0",
    docs_url="/api/docs" if not settings.is_production else None,
    redoc_url=None,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept"],
    expose_headers=["Content-Disposition", "X-RateLimit-Limit", "X-RateLimit-Remaining"],
)
app.add_middleware(
    RateLimitMiddleware,
    per_minute=settings.rate_limit_per_minute,
    login_per_minute=settings.login_rate_limit_per_minute,
)


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    logger.exception("Unhandled API error on %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=500,
        content={"detail": "An unexpected server error occurred. Please try again."},
    )


@app.get("/", include_in_schema=False)
def root():
    return {
        "name": "MMUST CBT API",
        "institution": "Masinde Muliro University of Science and Technology",
        "status": "operational",
        "server_time": utcnow().isoformat(),
    }


@app.get("/api/health", tags=["System"])
def health():
    return {
        "status": "ok",
        "service": "mmust-cbt-api",
        "server_time": utcnow().isoformat(),
    }


for api_router in [
    auth.router,
    students.router,
    examinations.router,
    violations.router,
    lecturer_dashboard.router,
    lecturer_monitoring.router,
    lecturer_questions.router,
    lecturer_exams.router,
    lecturer_results.router,
    lecturer_settings.router,
    monitor_ws.router,
]:
    app.include_router(api_router, prefix="/api")
