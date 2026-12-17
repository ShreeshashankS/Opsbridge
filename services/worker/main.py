"""Worker process: an RQ worker plus the SLA sweep scheduler.

Both live in one container because they share the same database session logic
and the same failure mode — a worker that is down stops the sweep anyway, so
splitting them into two containers would double the things to keep healthy
without adding resilience.
"""

from __future__ import annotations

import logging
import os
import threading
import time

from rq import Worker

from app.core.config import settings
from app.core.logging import configure_logging
from app.core.queue import enqueue_sla_sweep, get_queue, get_redis

logger = logging.getLogger(__name__)


def _start_sweep_scheduler(interval_seconds: int) -> threading.Thread:
    def loop() -> None:
        # A short initial delay lets the API finish its migrations first.
        time.sleep(10)
        while True:
            try:
                enqueue_sla_sweep()
            except Exception:  # noqa: BLE001 - the loop must survive a Redis blip
                logger.exception("SLA sweep could not be enqueued")
            time.sleep(interval_seconds)

    thread = threading.Thread(target=loop, name="sla-sweep-scheduler", daemon=True)
    thread.start()
    return thread


def main() -> None:
    configure_logging()
    settings.check_secrets()

    logger.info(
        "Worker starting",
        extra={
            "queue": settings.rq_queue_name,
            "sweep_interval_seconds": settings.sla_sweep_interval_seconds,
            "model_artifact": settings.model_artifact_path,
        },
    )

    if not os.path.exists(settings.model_artifact_path):
        # Not fatal: the worker still records breaches. Classification jobs will
        # fail loudly and say why, which is better than exiting and taking the
        # sweep down with it.
        logger.error(
            "Model artifact missing at %s — classification jobs will fail until "
            "`make train` has been run.",
            settings.model_artifact_path,
        )

    _start_sweep_scheduler(settings.sla_sweep_interval_seconds)

    worker = Worker(
        [get_queue()],
        connection=get_redis(),
        name=f"opsbridge-{os.uname().nodename}",
    )
    worker.work(with_scheduler=False)


if __name__ == "__main__":
    main()
