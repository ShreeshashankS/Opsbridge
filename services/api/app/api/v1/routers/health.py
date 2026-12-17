"""Health check.

Used by the container healthcheck, by the load balancer target group, and by
humans. It reports each dependency separately so a failing Redis shows up as a
degradation rather than a mystery 500 on a ticket endpoint.
"""

from __future__ import annotations

import logging
import os

from fastapi import APIRouter, Response, status
from sqlalchemy import text

from app.core.config import settings
from app.core.queue import ping_redis
from app.db import get_engine
from app.schemas import HealthResponse

logger = logging.getLogger(__name__)

router = APIRouter(tags=["health"])

VERSION = "0.1.0"


def _database_status() -> str:
    try:
        engine = get_engine()
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return "ok"
    except Exception as exc:  # noqa: BLE001 - health checks report, never raise
        logger.error("Database health check failed: %s", exc)
        return "unavailable"


def _model_status() -> str:
    # Read the environment first: the worker (and tests) point at the artifact
    # through MODEL_ARTIFACT_PATH, which can move after the settings object was
    # constructed.
    path = os.environ.get("MODEL_ARTIFACT_PATH") or settings.model_artifact_path
    if os.path.exists(path):
        return "available"
    return "missing"


@router.get("/health", response_model=HealthResponse, summary="Health check")
def health(response: Response) -> HealthResponse:
    database = _database_status()
    redis = "ok" if ping_redis() else "unavailable"
    model = _model_status()

    if database != "ok":
        overall = "unhealthy"
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    elif redis != "ok" or model != "available":
        # The API still serves reads and writes; only automatic classification
        # is affected, so this is degraded rather than down.
        overall = "degraded"
    else:
        overall = "ok"

    return HealthResponse(
        status=overall,
        database=database,
        redis=redis,
        model=model,
        version=VERSION,
    )
