"""Periodic SLA sweep.

Records an `sla_breached` audit event for every open ticket past its deadline.
The sweep is idempotent, so running it every few minutes only ever adds one
event per breach.
"""

from __future__ import annotations

import logging

from sqlmodel import Session

from app.core.logging import bind_request_id, reset_request_id
from app.db import get_engine
from app.services.sla_service import sweep_breaches

logger = logging.getLogger(__name__)


def run() -> dict[str, object]:
    token = bind_request_id("job-sla-sweep")
    try:
        with Session(get_engine()) as session:
            breached = sweep_breaches(session)
            if breached:
                logger.warning("SLA sweep recorded %d new breach(es)", len(breached))
            return {
                "status": "ok",
                "newly_breached": len(breached),
                "ticket_ids": [str(ticket.id) for ticket in breached],
            }
    finally:
        reset_request_id(token)
