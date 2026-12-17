"""Applying a classification to a ticket.

This module holds the one implementation of "what happens when a ticket is
classified". Both the RQ worker job and the API's CLASSIFY_INLINE development
path call it, so the two can never drift apart.
"""

from __future__ import annotations

import logging
import uuid

from sqlmodel import Session, select

from app.models.base import utcnow
from app.models.enums import Priority, TicketEventType, TicketStatus
from app.models.ticket import Prediction, Ticket, TicketEvent
from app.services import sla_service
from classifier import ModelUnavailableError, PredictionResult, get_predictor
from classifier.priority import explain

logger = logging.getLogger(__name__)


class TicketClassificationSkipped(Exception):
    """The ticket is not in a state that should be classified."""


def build_text(ticket: Ticket) -> str:
    """The text handed to the model.

    Subject first because it usually carries the intent, description second for
    detail. TF-IDF does not care about order, but this keeps the string readable
    in debug output and in the review UI.
    """
    return f"{ticket.subject}. {ticket.description}".strip()


def apply_prediction(
    session: Session,
    ticket_id: uuid.UUID,
    *,
    predictor=None,
) -> Prediction | None:
    """Classify a ticket and persist the result.

    Idempotent: if a prediction already exists for this ticket and model version
    it is returned unchanged. Combined with the unique constraint on
    (ticket_id, model_version), a re-delivered queue job is a no-op.

    Returns None when the ticket does not exist. Raises ModelUnavailableError
    when the artifact is missing — the caller decides how loudly to fail.
    """
    ticket = session.get(Ticket, ticket_id)
    if ticket is None:
        logger.warning("Classification requested for unknown ticket %s", ticket_id)
        return None

    predictor = predictor or get_predictor()

    existing = session.exec(
        select(Prediction).where(
            Prediction.ticket_id == ticket.id,
            Prediction.model_version == predictor.model_version,
        )
    ).first()
    if existing is not None:
        logger.info(
            "Ticket already classified by this model version; skipping",
            extra={"ticket_id": str(ticket.id), "model_version": predictor.model_version},
        )
        return existing

    text = build_text(ticket)
    result: PredictionResult = predictor.predict(text)

    prediction = Prediction(
        ticket_id=ticket.id,
        predicted_intent=result.intent,
        confidence=result.confidence,
        runner_up_intent=result.runner_up_intent,
        runner_up_confidence=result.runner_up_confidence,
        is_low_confidence=result.is_low_confidence,
        model_version=result.model_version,
    )
    session.add(prediction)

    recommendation = explain(result.intent, text)
    previous_priority = ticket.priority

    # The rule the whole design turns on: a confident prediction may set the
    # recommended priority; an unconfident one must not decide anything on its
    # own, so the priority stays provisional and the ticket is parked for review.
    #
    # Even a confident prediction never overwrites a priority an operator chose.
    # `priority_source` is what makes that check possible without guessing from
    # the audit trail.
    priority_applied = (
        not result.is_low_confidence and ticket.priority_source == "provisional"
    )

    if priority_applied:
        ticket.priority = _valid_priority(recommendation["priority"])
        ticket.priority_source = "model"
        # The deadline is a function of the priority, so moving the priority
        # without moving the deadline would leave the ticket with a 4-hour window
        # labelled urgent.
        policies = sla_service.get_policies(session)
        ticket.sla_deadline = sla_service.compute_deadline(
            ticket.created_at, ticket.priority, policies
        )

    ticket.ai_suggested_priority = _valid_priority(recommendation["priority"])
    ticket.current_intent = result.intent

    if ticket.status == TicketStatus.NEW.value:
        ticket.status = TicketStatus.TRIAGED
    ticket.updated_at = utcnow()
    session.add(ticket)

    session.add(
        TicketEvent(
            ticket_id=ticket.id,
            event_type=TicketEventType.PREDICTION_CREATED,
            payload={
                "prediction_id": None,  # filled after flush
                "model_version": result.model_version,
                "intent": result.intent,
                "confidence": round(float(result.confidence), 4),
                "runner_up_intent": result.runner_up_intent,
                "runner_up_confidence": (
                    round(float(result.runner_up_confidence), 4)
                    if result.runner_up_confidence is not None
                    else None
                ),
                "is_low_confidence": result.is_low_confidence,
                "recommended_priority": recommendation["priority"],
                "recommended_team": recommendation["team"],
                "priority_applied": priority_applied,
                "previous_priority": previous_priority,
                "recommendation_source": recommendation["source"],
                "recommendation_detail": recommendation["detail"],
            },
        )
    )

    session.commit()
    session.refresh(prediction)

    # Backfill the id into the event payload now that the row has one.
    _backfill_event_prediction_id(session, ticket.id, prediction.id)

    logger.info(
        "Ticket classified",
        extra={
            "ticket_id": str(ticket.id),
            "intent": result.intent,
            "confidence": round(float(result.confidence), 4),
            "low_confidence": result.is_low_confidence,
        },
    )
    return prediction


def _backfill_event_prediction_id(
    session: Session, ticket_id: uuid.UUID, prediction_id: uuid.UUID
) -> None:
    event = session.exec(
        select(TicketEvent)
        .where(
            TicketEvent.ticket_id == ticket_id,
            TicketEvent.event_type == TicketEventType.PREDICTION_CREATED.value,
        )
        .order_by(TicketEvent.created_at.desc())  # type: ignore[attr-defined]
    ).first()
    if event is None:  # pragma: no cover - defensive
        return
    payload = dict(event.payload or {})
    payload["prediction_id"] = str(prediction_id)
    event.payload = payload
    session.add(event)
    session.commit()


def _valid_priority(value: str) -> str:
    try:
        return Priority(value).value
    except ValueError:
        return Priority.MEDIUM.value


def enqueue_or_run(
    session: Session,
    ticket_id: uuid.UUID,
    *,
    inline: bool,
) -> None:
    """Dispatch classification, inline or through the queue.

    Inline mode exists so the stack is demoable without Redis. Anything but
    local development should leave CLASSIFY_INLINE=false and run the worker.
    """
    if inline:
        try:
            apply_prediction(session, ticket_id)
        except ModelUnavailableError as exc:
            logger.error(
                "Inline classification skipped: %s. The ticket stays in 'new'.", exc
            )
        return

    from app.core.queue import enqueue_classification

    enqueue_classification(ticket_id)
