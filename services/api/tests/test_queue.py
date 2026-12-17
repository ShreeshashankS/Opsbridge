"""Queue job identifiers.

RQ validates job ids and raises ValueError for characters outside
``[A-Za-z0-9_-]``. A colon in the id made every ticket creation fail with a
500 *after* the ticket had been committed, so the format is pinned by a test
rather than left to the caller's memory.
"""

from __future__ import annotations

import uuid

from app.core.queue import classification_job_id


def test_classification_job_id_is_accepted_by_rq() -> None:
    from rq.job import validate_job_id

    job_id = classification_job_id(uuid.uuid4())

    # Raises ValueError if the id contains anything RQ rejects.
    validate_job_id(job_id)


def test_classification_job_id_is_deterministic_per_ticket() -> None:
    ticket_id = uuid.uuid4()

    assert classification_job_id(ticket_id) == classification_job_id(ticket_id)
    assert classification_job_id(ticket_id) != classification_job_id(uuid.uuid4())


def test_classification_job_id_contains_only_rq_safe_characters() -> None:
    job_id = classification_job_id(uuid.uuid4())

    assert job_id.startswith("classify-")
    assert all(character.isalnum() or character in "-_" for character in job_id)
