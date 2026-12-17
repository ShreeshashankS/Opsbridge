"""Webhook ingestion with at-least-once delivery semantics.

External producers deliver at least once, so the same event arrives more than
once in practice — retries after a timeout, an operator replaying a failed
batch, two load-balanced producers racing. Correctness here comes from one rule:

    the `integration_events` insert is the deduplication, not a check before it.

A SELECT-then-INSERT races: two concurrent deliveries both see "not present"
and both proceed. Relying on the UNIQUE constraint means the database decides,
exactly once, atomically.

A failed delivery is the exception: a retry of an event that previously failed
is reprocessed rather than short-circuited, because "we recorded it but could
not act on it" is exactly the state a retry should repair.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.models.base import utcnow
from app.models.enums import IntegrationEventStatus
from app.models.ops import IntegrationEvent
from app.models.ticket import Ticket
from app.schemas import CRMWebhookPayload, WebhookAccepted
from app.services import ticket_service

logger = logging.getLogger(__name__)

INTEGRATION_SOURCE = "crm"


class WebhookProcessingError(Exception):
    """Processing failed after the event was recorded."""


def process_crm_event(
    session: Session,
    payload: CRMWebhookPayload,
    *,
    now: datetime | None = None,
) -> WebhookAccepted:
    """Record and process one CRM delivery, idempotently."""
    now = now or utcnow()

    event = IntegrationEvent(
        external_event_id=payload.event_id,
        source=INTEGRATION_SOURCE,
        event_type=payload.event_type,
        status=IntegrationEventStatus.RECEIVED,
        payload=payload.model_dump(mode="json"),
        received_at=now,
    )
    session.add(event)

    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        existing = _find_event(session, payload.event_id)
        if existing is None:  # pragma: no cover - the row must exist after a conflict
            return WebhookAccepted(
                accepted=True, duplicate=True, ticket_id=None, status="unknown"
            )
        if existing.status != IntegrationEventStatus.FAILED.value:
            # Already handled (or in flight). Report the original outcome.
            return WebhookAccepted(
                accepted=True,
                duplicate=True,
                ticket_id=existing.ticket_id,
                status=str(existing.status),
            )
        # Previously failed: fall through and try again with the same row.
        logger.info(
            "Retrying previously failed webhook", extra={"external_event_id": payload.event_id}
        )
        existing.status = IntegrationEventStatus.RECEIVED
        existing.error = None
        existing.processed_at = None
        session.add(existing)
        session.commit()
        return _process(session, existing, payload, now)

    return _process(session, event, payload, now)


def _process(
    session: Session,
    event: IntegrationEvent,
    payload: CRMWebhookPayload,
    now: datetime,
) -> WebhookAccepted:
    event_id = event.id

    try:
        existing_ticket = _ticket_for_external_ref(session, payload)
        if existing_ticket is not None:
            # A different event id carrying the same ticket reference: the
            # producer retried with a fresh id. Report it as the same delivery.
            _mark_processed(session, event_id, existing_ticket.id, now)
            logger.info(
                "Webhook matched an existing ticket by external_ref",
                extra={"external_event_id": payload.event_id},
            )
            return WebhookAccepted(
                accepted=True,
                duplicate=True,
                ticket_id=existing_ticket.id,
                status=IntegrationEventStatus.PROCESSED.value,
            )

        ticket = ticket_service.create_ticket(
            session,
            customer_id=payload.ticket.customer_id,
            subject=payload.ticket.subject,
            description=payload.ticket.description,
            priority=payload.ticket.priority.value if payload.ticket.priority else None,
            source=INTEGRATION_SOURCE,
            external_ref=payload.ticket.external_ref,
            now=now,
            commit=False,  # committed together with the event row below
        )

        _mark_processed(session, event_id, ticket.id, now, commit=False)
        session.commit()

        logger.info(
            "Webhook processed",
            extra={"external_event_id": payload.event_id, "ticket_id": str(ticket.id)},
        )
        return WebhookAccepted(
            accepted=True,
            duplicate=False,
            ticket_id=ticket.id,
            status=IntegrationEventStatus.PROCESSED.value,
        )

    except Exception as exc:  # noqa: BLE001 - recorded, then surfaced to the caller
        session.rollback()
        _mark_failed(session, payload.event_id, str(exc))
        logger.exception(
            "Webhook processing failed", extra={"external_event_id": payload.event_id}
        )
        raise WebhookProcessingError(str(exc)) from exc


def _find_event(session: Session, external_event_id: str) -> IntegrationEvent | None:
    return session.exec(
        select(IntegrationEvent).where(
            IntegrationEvent.external_event_id == external_event_id
        )
    ).first()


def _ticket_for_external_ref(
    session: Session, payload: CRMWebhookPayload
) -> Ticket | None:
    ref = payload.ticket.external_ref
    if not ref:
        return None
    return session.exec(select(Ticket).where(Ticket.external_ref == ref)).first()


def _mark_processed(
    session: Session,
    event_id: uuid.UUID,
    ticket_id: uuid.UUID,
    now: datetime,
    *,
    commit: bool = True,
) -> None:
    event = session.get(IntegrationEvent, event_id)
    if event is None:  # pragma: no cover - defensive
        return
    event.status = IntegrationEventStatus.PROCESSED
    event.ticket_id = ticket_id
    event.processed_at = now
    event.error = None
    session.add(event)
    if commit:
        session.commit()


def _mark_failed(session: Session, external_event_id: str, error: str) -> None:
    # A fresh transaction: the one that failed has been rolled back.
    event = _find_event(session, external_event_id)
    if event is None:  # pragma: no cover - defensive
        return
    event.status = IntegrationEventStatus.FAILED
    event.error = error[:2000]
    event.processed_at = utcnow()
    session.add(event)
    session.commit()
