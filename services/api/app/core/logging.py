"""Structured logging.

JSON in deployed environments so CloudWatch can index the fields; human-readable
lines locally. A request id is attached to every record from a context variable,
which is what makes a single ticket's lifecycle traceable across API and worker.
"""

from __future__ import annotations

import logging
import sys
from contextvars import ContextVar
from typing import Any

from pythonjsonlogger import json as json_logger

from app.core.config import settings

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)
"""Identifier correlating every log line produced while handling one request/job."""


class RequestIdFilter(logging.Filter):
    """Injects the current request id into every record."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_var.get()
        return True


def configure_logging() -> None:
    """Install a single stdout handler on the root logger."""
    handler = logging.StreamHandler(sys.stdout)
    handler.addFilter(RequestIdFilter())

    if settings.is_production or settings.environment == "staging":
        formatter: logging.Formatter = json_logger.JsonFormatter(
            "%(asctime)s %(levelname)s %(name)s %(message)s %(request_id)s",
            rename_fields={"asctime": "timestamp", "levelname": "level", "name": "logger"},
            timestamp=True,
        )
    else:
        formatter = logging.Formatter(
            "%(asctime)s %(levelname)-8s %(name)s [%(request_id)s] %(message)s",
            datefmt="%H:%M:%S",
        )

    handler.setFormatter(formatter)

    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(settings.log_level.upper())

    # Uvicorn installs its own handlers; let the root configuration own the output.
    for noisy in ("uvicorn", "uvicorn.access", "uvicorn.error"):
        logging.getLogger(noisy).handlers.clear()
        logging.getLogger(noisy).propagate = True

    # SQLAlchemy echoes every statement at INFO; only surface it when asked for.
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)


def bind_request_id(request_id: str | None) -> Any:
    """Set the request id for the current context; returns the reset token."""
    return request_id_var.set(request_id)


def reset_request_id(token: Any) -> None:
    request_id_var.reset(token)
