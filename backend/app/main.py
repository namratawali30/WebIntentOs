import logging
import os
from pathlib import Path
import sqlite3

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.analytics import router as analytics_router
from app.api.audit import router as audit_router
from app.api.auth import router as auth_router
from app.api.executions import router as execution_router
from app.api.integrations import router as integrations_router
from app.api.intents import router as intent_router
from app.api.mock_ops import router as mock_ops_router
from app.api.templates import router as template_router
from app.api.webhooks import router as webhooks_router
from app.api.workflows import router as workflow_router


logger = logging.getLogger(__name__)


def is_production_env() -> bool:
    return os.getenv("WEBINTENTOS_ENV", "development").strip().lower() == "production"


def create_app() -> FastAPI:
    production = is_production_env()
    enable_docs = (
        os.getenv("WEBINTENTOS_ENABLE_DOCS", "false" if production else "true")
        .strip()
        .lower()
        == "true"
    )
    debug_enabled = (
        not production
        and os.getenv("WEBINTENTOS_DEBUG", "false").strip().lower() == "true"
    )

    application = FastAPI(
        title="WebIntentOS API",
        description="Intent-based workflow execution platform",
        version="1.2.0",
        debug=debug_enabled,
        docs_url="/docs" if enable_docs else None,
        redoc_url="/redoc" if enable_docs else None,
        openapi_url="/openapi.json" if enable_docs else None,
    )

    @application.exception_handler(sqlite3.Error)
    async def handle_sqlite_error(request: Request, exc: sqlite3.Error) -> JSONResponse:
        logger.exception("Unhandled database error on %s %s", request.method, request.url.path)
        return JSONResponse(
            status_code=500,
            content={"detail": "A database error occurred. Please try again later."},
        )

    @application.middleware("http")
    async def add_security_headers(request: Request, call_next):
        response = await call_next(request)
        path = request.url.path

        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = (
            "camera=(), microphone=(), geolocation=(), payment=()"
        )
        response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
        response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
        response.headers["X-Permitted-Cross-Domain-Policies"] = "none"

        if path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
            response.headers["Content-Security-Policy"] = (
                "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"
            )
        elif path.startswith("/mock-operations") and not path.startswith("/mock-operations/api"):
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; style-src 'self'; script-src 'self'; "
                "connect-src 'self'; frame-ancestors 'none'; base-uri 'self'"
            )

        forwarded_proto = request.headers.get("x-forwarded-proto", "")
        if production and (request.url.scheme == "https" or forwarded_proto == "https"):
            response.headers["Strict-Transport-Security"] = (
                "max-age=31536000; includeSubDomains"
            )

        return response

    allowed_hosts_raw = os.getenv("WEBINTENTOS_ALLOWED_HOSTS", "").strip()
    if allowed_hosts_raw:
        allowed_hosts = [h.strip() for h in allowed_hosts_raw.split(",") if h.strip()]
        if allowed_hosts:
            application.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed_hosts)

    application.include_router(auth_router)
    application.include_router(intent_router)
    application.include_router(workflow_router)
    application.include_router(execution_router)
    application.include_router(template_router)
    application.include_router(analytics_router)
    application.include_router(integrations_router)
    application.include_router(audit_router)
    application.include_router(webhooks_router)
    application.include_router(mock_ops_router)

    mock_site_directory = Path(__file__).resolve().parent / "mock_site"
    application.mount(
        "/mock-operations",
        StaticFiles(
            directory=str(mock_site_directory),
            html=True,
        ),
        name="mock-operations",
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=_get_cors_origins(),
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "Authorization"],
        expose_headers=["Retry-After"],
        max_age=600,
    )

    @application.get("/api/health")
    async def health_check() -> dict[str, str]:
        return {
            "status": "healthy",
            "application": "WebIntentOS",
        }

    @application.get("/")
    async def root() -> dict[str, str]:
        return {
            "message": "Welcome to WebIntentOS"
        }

    return application


def _get_cors_origins() -> list[str]:
    raw_origins = os.getenv(
        "WEBINTENTOS_CORS_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173",
    )
    origins = [
        origin.strip()
        for origin in raw_origins.split(",")
        if origin.strip() and origin.strip() != "*"
    ]
    return origins or ["http://localhost:5173"]


app = create_app()
