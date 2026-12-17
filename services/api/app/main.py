"""OpsBridge API application factory and entrypoint."""

from __future__ import annotations

import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1.router import api_router
from app.api.v1.routers import health as health_router
from app.core.config import settings
from app.core.logging import bind_request_id, configure_logging, reset_request_id

configure_logging()
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    # Refuse to boot a production deployment that still carries template secrets.
    settings.check_secrets()

    logger.info(
        "OpsBridge API starting",
        extra={
            "environment": settings.environment,
            "classify_inline": settings.classify_inline,
            "confidence_threshold": settings.confidence_threshold,
        },
    )
    if not settings.classify_inline:
        logger.info("Classification is queued to Redis; ensure the worker is running")

    yield

    logger.info("OpsBridge API stopping")


app = FastAPI(
    title="OpsBridge API",
    version="0.1.0",
    description=(
        "Support operations for a fintech: ticket management, AI-assisted triage, "
        "SLA monitoring and analytics.\n\n"
        "The model recommends an intent and priority; a human reviews and can "
        "override both. Predictions are immutable and every correction is recorded "
        "alongside them."
    ),
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID"],
)


@app.middleware("http")
async def request_context(request: Request, call_next):
    """Attach a request id to every log line and echo it back to the client."""
    request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
    token = bind_request_id(request_id)
    try:
        response = await call_next(request)
    finally:
        reset_request_id(token)

    response.headers["X-Request-ID"] = request_id
    return response


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Last-resort handler.

    Logs the stack trace server-side and returns a body that reveals nothing
    about the internals, while the request id lets an operator find the trace.
    """
    logger.exception("Unhandled error handling %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "detail": "An internal error occurred. Quote the request id when reporting it.",
            "request_id": request.headers.get("X-Request-ID"),
        },
    )


app.include_router(health_router.router)
app.include_router(api_router)
