"""Redis connection and RQ queue helpers.

Enqueue failures are logged rather than raised: a ticket that was accepted and
stored should not fail because the queue is briefly unreachable. The ticket
keeps its `new` status and the reconciliation job picks it up.
"""

from __future__ import annotations

import logging
import uuid
from functools import lru_cache

from redis import Redis
from redis.exceptions import RedisError
from rq import Queue

from app.core.config import settings

logger = logging.getLogger(__name__)

CLASSIFY_JOB = "jobs.classify_ticket.run"
SLA_SWEEP_JOB = "jobs.sla_sweep.run"


@lru_cache
def get_redis() -> Redis:
    return Redis.from_url(settings.redis_url)


@lru_cache
def get_queue() -> Queue:
    return Queue(settings.rq_queue_name, connection=get_redis())


def classification_job_id(ticket_id: uuid.UUID) -> str:
    """Deterministic RQ job id for a ticket.

    RQ accepts letters, digits, underscores and dashes only — a colon raises
    ValueError at enqueue time, which is exactly how the first create-ticket
    attempt failed. Kept as a named function so a test can pin the format.
    """
    return f"classify-{ticket_id}"


def enqueue_classification(ticket_id: uuid.UUID) -> bool:
    """Queue a classification job.

    `job_id` is derived from the ticket id, so RQ itself collapses duplicate
    enqueues for the same ticket within the job's lifetime — a second layer of
    protection behind the (ticket_id, model_version) unique constraint.
    """
    try:
        get_queue().enqueue(
            CLASSIFY_JOB,
            str(ticket_id),
            # RQ job ids allow letters, digits, underscores and dashes only —
            # a colon here raises ValueError and would fail the create request.
            job_id=classification_job_id(ticket_id),
            job_timeout="2m",
            result_ttl=3600,
            failure_ttl=86400,
        )
        return True
    except (RedisError, ValueError) as exc:
        # Enqueueing is best-effort by contract: the ticket is already stored,
        # and failing the request because the queue is unreachable (or the job
        # id is rejected) would lose work the user believes failed.
        logger.error(
            "Could not enqueue classification for ticket %s: %s", ticket_id, exc
        )
        return False


def enqueue_sla_sweep() -> bool:
    try:
        get_queue().enqueue(
            SLA_SWEEP_JOB,
            job_id="sla-sweep",
            job_timeout="5m",
            result_ttl=300,
        )
        return True
    except RedisError as exc:
        logger.error("Could not enqueue SLA sweep: %s", exc)
        return False


def ping_redis() -> bool:
    try:
        return bool(get_redis().ping())
    except Exception:  # noqa: BLE001 - health check reports, never raises
        return False
