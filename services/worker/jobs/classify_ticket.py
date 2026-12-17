"""Classify one ticket.

The job delegates to `app.services.classification_service`, the same code the
API runs when CLASSIFY_INLINE=true. Two implementations of "what a prediction
means for a ticket" would eventually disagree; there is only one.
"""

from __future__ import annotations

import logging
import uuid

from sqlmodel import Session

from app.core.logging import bind_request_id, reset_request_id
from app.db import get_engine
from app.services.classification_service import apply_prediction
from classifier import ModelUnavailableError

logger = logging.getLogger(__name__)


def run(ticket_id: str) -> dict[str, object]:
    """Classify a ticket by id.

    Raising is deliberate: RQ records the failure with a traceback and the job
    can be retried or inspected. Silently swallowing a missing model would leave
    tickets sitting in `new` with no explanation anywhere.
    """
    token = bind_request_id(f"job-{uuid.uuid4().hex[:8]}")
    parsed = uuid.UUID(ticket_id)

    try:
        with Session(get_engine()) as session:
            try:
                prediction = apply_prediction(session, parsed)
            except ModelUnavailableError as exc:
                logger.error(
                    "Refusing to classify ticket %s: %s", ticket_id, exc
                )
                raise

            if prediction is None:
                return {"ticket_id": ticket_id, "status": "not_found"}

            return {
                "ticket_id": ticket_id,
                "status": "classified",
                "intent": prediction.predicted_intent,
                "confidence": round(float(prediction.confidence), 4),
                "low_confidence": prediction.is_low_confidence,
                "model_version": prediction.model_version,
            }
    finally:
        reset_request_id(token)
