import logging
import re
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import storage
from .api import admin, analytics, auth, notifications, public, staff
from .config import get_settings
from .db import get_sessionmaker
from .errors import (
    ApiError,
    api_error_handler,
    http_error_handler,
    internal_error_handler,
    validation_error_handler,
)

logger = logging.getLogger("roadwatch")
_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    try:
        await storage.ensure_bucket()
    except Exception:  # storage may start after the API; uploads will surface errors
        logger.warning("object_storage_unavailable_at_startup")
    yield


_EVIDENCE_PATH = re.compile(r"^/api/v1/public/reports/[^/]+/evidence$")
_MULTIPART_OVERHEAD = 64 * 1024


def _reject_oversized_upload(request: Request) -> Response | None:
    """Refuse evidence uploads before multipart parsing spools them to disk."""
    if request.method != "POST" or not _EVIDENCE_PATH.match(request.url.path):
        return None
    length = request.headers.get("content-length")
    limit = get_settings().max_upload_bytes + _MULTIPART_OVERHEAD
    if length is None or not length.isdigit():
        code, status_code, message = "LENGTH_REQUIRED", 411, "Content-Length is required"
    elif int(length) > limit:
        code, status_code, message = "FILE_TOO_LARGE", 413, "The file is too large"
    else:
        return None
    return JSONResponse(
        {
            "code": code,
            "message": message,
            "request_id": request.state.request_id,
            "field_errors": [],
        },
        status_code=status_code,
    )


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="RoadWatch AI API (prototype)",
        version="0.1.0",
        description="Prototype API. AI outputs are suggestions only; no real notifications.",
        lifespan=lifespan,
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "Idempotency-Key",
            "X-Upload-Token",
            "X-Receipt-Token",
            "X-Request-ID",
            "X-RoadWatch-CSRF",
            "X-RoadWatch-Tenant",
        ],
        expose_headers=["X-Request-ID"],
    )

    @app.middleware("http")
    async def request_context(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        incoming = request.headers.get("x-request-id", "")
        request.state.request_id = incoming if _REQUEST_ID.match(incoming) else uuid.uuid4().hex
        rejected = _reject_oversized_upload(request)
        response = rejected if rejected is not None else await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        if (
            request.url.path.startswith("/api/v1/staff")
            or request.url.path.startswith("/api/v1/admin")
            or request.url.path.startswith("/api/v1/auth")
        ):
            response.headers["Cache-Control"] = "no-store"
        return response

    app.add_exception_handler(ApiError, api_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_exception_handler(StarletteHTTPException, http_error_handler)
    app.add_exception_handler(Exception, internal_error_handler)

    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        async with get_sessionmaker()() as session:
            await session.execute(text("SELECT 1"))
        return {
            "status": "ok",
            "demo_mode": settings.demo_mode,
            "ai_provider": settings.ai_provider,
            "real_notifications": False,
        }

    for module in (public, auth, staff, notifications, analytics, admin):
        app.include_router(module.router)
    return app


app = create_app()
