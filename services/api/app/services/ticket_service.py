"""Ticket lifecycle.

Every state change and the audit event describing it are written in the same
session and committed together. An audit trail that can disagree with the
ticket is worse than no audit trail at all.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import func
from sqlmodel import Session, select

from app.core.permissions import (
    Permission,
    can_act_on_ticket,
    can_override_prediction,
    can_transition,
    can_view_ticket,
    permissions_for,
)
from app.models.base import utcnow
from app.models.enums import (
    OPEN_STATUSES,
    Priority,
    TicketEventType,
    TicketStatus,
)
from app.models.ops import SlaPolicy
from app.models.ticket import Assignment, Prediction, Ticket, TicketAttachment, TicketEvent
from app.models.user import User
from app.schemas import (
    AttachmentRead,
    PredictionRead,
    SlaState,
    TicketDetail,
    TicketEventRead,
    TicketRead,
)
from app.services import sla_service

logger = logging.getLogger(__name__)


class TicketNotFoundError(LookupError):
    """The ticket id does not exist."""


class InvalidTransitionError(ValueError):
    """The requested status change is not allowed from the current status."""


class PermissionDeniedError(PermissionError):
    """The acting user may not perform this operation on this ticket."""


class ValidationError(ValueError):
    """The request is well-formed but not meaningful."""


# ------------------------------------------------------------------ helpers


def _emit(
    session: Session,
    *,
    ticket_id: uuid.UUID,
    event_type: TicketEventType,
    actor_id: uuid.UUID | None = None,
    payload: dict[str, Any] | None = None,
) -> TicketEvent:
    event = TicketEvent(
        ticket_id=ticket_id,
        actor_id=actor_id,
        event_type=event_type,
        payload=payload or {},
    )
    session.add(event)
    return event


def get_ticket(session: Session, ticket_id: uuid.UUID) -> Ticket:
    ticket = session.get(Ticket, ticket_id)
    if ticket is None:
        raise TicketNotFoundError(f"Ticket {ticket_id} not found")
    return ticket


def get_ticket_for_user(session: Session, ticket_id: uuid.UUID, user: User) -> Ticket:
    """Fetch a ticket, enforcing read access at the same time."""
    ticket = get_ticket(session, ticket_id)
    if not can_view_ticket(user, ticket):
        raise PermissionDeniedError("You do not have access to this ticket")
    return ticket


def latest_prediction(session: Session, ticket_id: uuid.UUID) -> Prediction | None:
    return session.exec(
        select(Prediction)
        .where(Prediction.ticket_id == ticket_id)
        .order_by(Prediction.created_at.desc())  # type: ignore[attr-defined]
        .limit(1)
    ).first()


def is_overridden(session: Session, ticket: Ticket) -> bool:
    """Has a human corrected the model on this ticket?"""
    correction = session.exec(
        select(TicketEvent.id)
        .where(
            TicketEvent.ticket_id == ticket.id,
            TicketEvent.event_type == TicketEventType.PREDICTION_OVERRIDDEN.value,
        )
        .limit(1)
    ).first()
    return correction is not None


# ----------------------------------------------------------------- creation


def create_ticket(
    session: Session,
    *,
    customer_id: str,
    subject: str,
    description: str,
    priority: str | None = None,
    source: str = "api",
    external_ref: str | None = None,
    actor_id: uuid.UUID | None = None,
    now: datetime | None = None,
    commit: bool = True,
) -> Ticket:
    """Create a ticket and set its SLA deadline.

    The priority here is provisional when the caller did not supply one: the
    column starts at medium and the worker replaces it with the model's
    recommendation once classification finishes. An operator-supplied priority
    is respected and never silently overwritten by the model.

    `commit=False` lets the webhook handler create the ticket and stamp its
    integration-event row in a single transaction, so a crash between the two
    cannot leave an event marked received with no record of what it produced.
    """
    now = now or utcnow()
    policies = sla_service.get_policies(session)
    effective_priority = priority or Priority.MEDIUM.value

    ticket = Ticket(
        customer_id=customer_id,
        subject=subject,
        description=description,
        priority=effective_priority,
        # Recorded explicitly so classification knows whether it may replace the
        # priority. An operator's decision is never overwritten by the model.
        priority_source="operator" if priority else "provisional",
        status=TicketStatus.NEW,
        source=source,
        external_ref=external_ref,
        sla_deadline=sla_service.compute_deadline(now, effective_priority, policies),
        created_at=now,
        updated_at=now,
    )
    session.add(ticket)
    session.flush()  # assign the id before writing the event

    _emit(
        session,
        ticket_id=ticket.id,
        event_type=TicketEventType.CREATED,
        actor_id=actor_id,
        payload={
            "subject": subject,
            "priority": effective_priority,
            "priority_source": "operator" if priority else "provisional",
            "source": source,
        },
    )
    if commit:
        session.commit()
        session.refresh(ticket)
    else:
        session.flush()

    logger.info(
        "Ticket created",
        extra={"ticket_id": str(ticket.id), "source": source, "priority": ticket.priority},
    )
    return ticket


# ------------------------------------------------------------------ update


def update_ticket(
    session: Session,
    ticket: Ticket,
    *,
    actor: User,
    subject: str | None = None,
    description: str | None = None,
    priority: str | None = None,
    status: str | None = None,
    current_intent: str | None = None,
) -> Ticket:
    """Apply a partial update, validating transitions and recording events."""
    if not can_act_on_ticket(actor, ticket):
        raise PermissionDeniedError("You cannot modify this ticket")

    changed: dict[str, Any] = {}

    if subject is not None and subject != ticket.subject:
        changed["subject"] = {"from": ticket.subject, "to": subject}
        ticket.subject = subject

    if description is not None and description != ticket.description:
        # Descriptions carry customer data; the audit entry records that it
        # changed without copying the text into the event payload.
        changed["description"] = {"changed": True}
        ticket.description = description

    if priority is not None and priority != ticket.priority:
        changed["priority"] = {"from": ticket.priority, "to": priority}
        ticket.priority = priority
        ticket.priority_source = "operator"
        # Moving the priority moves the clock. Recomputed from creation so the
        # deadline always reflects the current policy for the current priority.
        policies = sla_service.get_policies(session)
        ticket.sla_deadline = sla_service.compute_deadline(
            ticket.created_at, priority, policies
        )

    if current_intent is not None and current_intent != ticket.current_intent:
        changed["current_intent"] = {"from": ticket.current_intent, "to": current_intent}
        ticket.current_intent = current_intent

    if status is not None and status != ticket.status:
        if not can_transition(ticket.status, status):
            raise InvalidTransitionError(
                f"Cannot move a ticket from '{ticket.status}' to '{status}'"
            )
        previous = ticket.status
        ticket.status = status
        changed["status"] = {"from": previous, "to": status}

        if status == TicketStatus.RESOLVED.value and ticket.resolved_at is None:
            ticket.resolved_at = utcnow()
        if status == TicketStatus.IN_PROGRESS.value and ticket.first_response_at is None:
            ticket.first_response_at = utcnow()

        _emit(
            session,
            ticket_id=ticket.id,
            event_type=TicketEventType.STATUS_CHANGED,
            actor_id=actor.id,
            payload={"from": previous, "to": status},
        )

    if not changed:
        # Nothing to do. Returning without writing an event keeps the trail free
        # of no-op entries.
        return ticket

    ticket.updated_at = utcnow()
    _emit(
        session,
        ticket_id=ticket.id,
        event_type=TicketEventType.UPDATED,
        actor_id=actor.id,
        payload={"changes": changed},
    )
    session.add(ticket)
    session.commit()
    session.refresh(ticket)
    return ticket


# -------------------------------------------------------------- assignment


def assign_ticket(
    session: Session,
    ticket: Ticket,
    *,
    agent_id: uuid.UUID,
    actor: User,
) -> Ticket:
    """Assign (or reassign) a ticket to an agent."""
    if Permission.TICKETS_ASSIGN not in permissions_for(actor.role):
        raise PermissionDeniedError("You are not allowed to assign tickets")

    agent = session.get(User, agent_id)
    if agent is None:
        raise ValidationError(f"Agent {agent_id} does not exist")
    if not agent.is_active:
        raise ValidationError("Cannot assign a ticket to an inactive user")

    if ticket.assigned_agent_id == agent.id:
        return ticket

    now = utcnow()

    # Close out the previous assignment rather than deleting it: who held the
    # ticket and when is part of the audit trail.
    previous = ticket.assigned_agent_id
    if previous is not None:
        current = session.exec(
            select(Assignment)
            .where(
                Assignment.ticket_id == ticket.id,
                Assignment.unassigned_at.is_(None),  # type: ignore[attr-defined]
            )
            .order_by(Assignment.assigned_at.desc())  # type: ignore[attr-defined]
        ).first()
        if current is not None:
            current.unassigned_at = now
            session.add(current)

    session.add(
        Assignment(
            ticket_id=ticket.id,
            agent_id=agent.id,
            assigned_by_id=actor.id,
            assigned_at=now,
        )
    )

    ticket.assigned_agent_id = agent.id
    if ticket.status in (TicketStatus.NEW.value, TicketStatus.TRIAGED.value):
        ticket.status = TicketStatus.ASSIGNED
    ticket.updated_at = now
    session.add(ticket)

    _emit(
        session,
        ticket_id=ticket.id,
        event_type=TicketEventType.ASSIGNED,
        actor_id=actor.id,
        payload={
            "agent_id": str(agent.id),
            "agent_name": agent.name,
            "previous_agent_id": str(previous) if previous else None,
        },
    )
    session.commit()
    session.refresh(ticket)
    return ticket


# ----------------------------------------------------------------- feedback


def record_feedback(
    session: Session,
    ticket: Ticket,
    *,
    actor: User,
    corrected_intent: str | None = None,
    corrected_priority: str | None = None,
    reason: str | None = None,
) -> Ticket:
    """Record a human correction of the model's output.

    The `predictions` row is never touched. The correction is appended as an
    event carrying both the predicted and the corrected value, which is what
    makes the pair usable as a reviewed training example later.
    """
    if not can_override_prediction(actor, ticket):
        raise PermissionDeniedError(
            "You are not allowed to correct this ticket's prediction"
        )

    if corrected_intent is None and corrected_priority is None:
        raise ValidationError(
            "Provide corrected_intent, corrected_priority, or both; "
            "empty feedback is a no-op"
        )

    prediction = latest_prediction(session, ticket.id)
    now = utcnow()

    payload: dict[str, Any] = {
        "prediction_id": str(prediction.id) if prediction else None,
        "model_version": prediction.model_version if prediction else None,
        "predicted_intent": prediction.predicted_intent if prediction else None,
        "predicted_priority": ticket.ai_suggested_priority,
        "predicted_confidence": prediction.confidence if prediction else None,
        "corrected_intent": corrected_intent,
        "corrected_priority": corrected_priority,
        "reason": reason,
        "reviewer_id": str(actor.id),
    }

    if corrected_intent is not None:
        ticket.current_intent = corrected_intent
    if corrected_priority is not None:
        ticket.priority = corrected_priority
        ticket.priority_source = "operator"
        policies = sla_service.get_policies(session)
        ticket.sla_deadline = sla_service.compute_deadline(
            ticket.created_at, corrected_priority, policies
        )

    # A reviewed ticket has been triaged: a human has now looked at it.
    if ticket.status == TicketStatus.NEW.value:
        ticket.status = TicketStatus.TRIAGED

    ticket.updated_at = now
    session.add(ticket)
    _emit(
        session,
        ticket_id=ticket.id,
        event_type=TicketEventType.PREDICTION_OVERRIDDEN,
        actor_id=actor.id,
        payload=payload,
    )
    session.commit()
    session.refresh(ticket)

    logger.info(
        "Prediction reviewed",
        extra={"ticket_id": str(ticket.id), "reviewer_id": str(actor.id)},
    )
    return ticket


def add_comment(
    session: Session, ticket: Ticket, *, actor: User, body: str
) -> TicketEvent:
    if not can_act_on_ticket(actor, ticket):
        raise PermissionDeniedError("You cannot comment on this ticket")
    if not body.strip():
        raise ValidationError("Comment body must not be empty")

    if ticket.first_response_at is None:
        ticket.first_response_at = utcnow()
    ticket.updated_at = utcnow()
    session.add(ticket)

    event = _emit(
        session,
        ticket_id=ticket.id,
        event_type=TicketEventType.COMMENT_ADDED,
        actor_id=actor.id,
        payload={"body": body},
    )
    session.commit()
    session.refresh(event)
    return event


# -------------------------------------------------------------- serialising


def serialize(
    ticket: Ticket,
    *,
    policies: dict[str, SlaPolicy] | None = None,
    now: datetime | None = None,
) -> TicketRead:
    state: SlaState = sla_service.evaluate(ticket, now=now, policies=policies)
    return TicketRead(
        id=ticket.id,
        customer_id=ticket.customer_id,
        subject=ticket.subject,
        description=ticket.description,
        priority=Priority(ticket.priority),
        status=TicketStatus(ticket.status),
        ai_suggested_priority=ticket.ai_suggested_priority,
        current_intent=ticket.current_intent,
        assigned_agent_id=ticket.assigned_agent_id,
        source=ticket.source,
        external_ref=ticket.external_ref,
        sla_deadline=ticket.sla_deadline,
        first_response_at=ticket.first_response_at,
        resolved_at=ticket.resolved_at,
        created_at=ticket.created_at,
        updated_at=ticket.updated_at,
        sla=state,
    )


def serialize_detail(
    session: Session,
    ticket: Ticket,
    *,
    policies: dict[str, SlaPolicy] | None = None,
    now: datetime | None = None,
) -> TicketDetail:
    base = serialize(ticket, policies=policies, now=now)
    prediction = latest_prediction(session, ticket.id)

    events = session.exec(
        select(TicketEvent)
        .where(TicketEvent.ticket_id == ticket.id)
        .order_by(TicketEvent.created_at.asc())  # type: ignore[attr-defined]
    ).all()

    attachments = session.exec(
        select(TicketAttachment)
        .where(TicketAttachment.ticket_id == ticket.id)
        .order_by(TicketAttachment.created_at.asc())  # type: ignore[attr-defined]
    ).all()

    return TicketDetail(
        **base.model_dump(),
        prediction=(
            PredictionRead.model_validate(prediction) if prediction is not None else None
        ),
        events=[TicketEventRead.model_validate(event) for event in events],
        attachments=[AttachmentRead.model_validate(item) for item in attachments],
        is_overridden=is_overridden(session, ticket),
    )


# ------------------------------------------------------------------ listing


def list_tickets(
    session: Session,
    *,
    actor: User,
    status: list[str] | None = None,
    priority: list[str] | None = None,
    intent: str | None = None,
    assigned_agent_id: uuid.UUID | None = None,
    unassigned_only: bool = False,
    sla_status: str | None = None,
    search: str | None = None,
    sort: str = "-created_at",
    limit: int = 25,
    offset: int = 0,
) -> tuple[list[Ticket], int]:
    """Filtered, sorted, paginated ticket list plus the unpaged total."""
    statement = select(Ticket)

    # Agents only see their own work and the unclaimed queue. Applied in SQL
    # rather than after the fact so the pagination total stays honest.
    if actor.role not in ("supervisor", "admin"):
        statement = statement.where(
            (Ticket.assigned_agent_id == actor.id)
            | (Ticket.assigned_agent_id.is_(None))  # type: ignore[attr-defined]
        )

    if status:
        statement = statement.where(Ticket.status.in_(status))  # type: ignore[attr-defined]
    if priority:
        statement = statement.where(Ticket.priority.in_(priority))  # type: ignore[attr-defined]
    if intent:
        statement = statement.where(Ticket.current_intent == intent)
    if assigned_agent_id is not None:
        statement = statement.where(Ticket.assigned_agent_id == assigned_agent_id)
    if unassigned_only:
        statement = statement.where(Ticket.assigned_agent_id.is_(None))  # type: ignore[attr-defined]
    if search:
        pattern = f"%{search}%"
        statement = statement.where(
            (Ticket.subject.ilike(pattern)) | (Ticket.description.ilike(pattern))  # type: ignore[attr-defined]
        )
    if sla_status:
        statement = _apply_sla_filter(statement, sla_status)

    total = session.exec(select(func.count()).select_from(statement.subquery())).one()

    statement = _apply_sort(statement, sort).limit(limit).offset(offset)
    tickets = list(session.exec(statement).all())
    return tickets, int(total)


def _apply_sla_filter(statement: Any, sla_status: str) -> Any:
    now = utcnow()
    open_statuses = tuple(OPEN_STATUSES)

    if sla_status == "breached":
        return statement.where(
            Ticket.sla_deadline < now,
            Ticket.status.in_(open_statuses),  # type: ignore[attr-defined]
        )
    if sla_status == "open":
        return statement.where(Ticket.status.in_(open_statuses))  # type: ignore[attr-defined]
    if sla_status == "met":
        return statement.where(
            Ticket.resolved_at.is_not(None),  # type: ignore[attr-defined]
            Ticket.resolved_at <= Ticket.sla_deadline,
        )
    if sla_status == "on_track":
        # An approximation at the SQL level: "deadline still ahead and open".
        # The exact at-risk boundary lives in sla_service and is applied per row
        # when serialising, so the detail view is always exact.
        return statement.where(
            Ticket.sla_deadline >= now,
            Ticket.status.in_(open_statuses),  # type: ignore[attr-defined]
        )
    raise ValidationError(f"Unknown sla_status filter: {sla_status}")


_SORTABLE = {
    "created_at": Ticket.created_at,
    "updated_at": Ticket.updated_at,
    "sla_deadline": Ticket.sla_deadline,
    "priority": Ticket.priority,
    "status": Ticket.status,
}


def _apply_sort(statement: Any, sort: str) -> Any:
    descending = sort.startswith("-")
    field = sort.lstrip("-")
    column = _SORTABLE.get(field)
    if column is None:
        raise ValidationError(
            f"Cannot sort by '{field}'. Choose one of: {', '.join(sorted(_SORTABLE))}"
        )
    return statement.order_by(column.desc() if descending else column.asc())  # type: ignore[attr-defined]


def open_ticket_count(session: Session, *, actor: User | None = None) -> int:
    statement = select(func.count()).select_from(Ticket).where(
        Ticket.status.in_(tuple(OPEN_STATUSES))  # type: ignore[attr-defined]
    )
    if actor is not None and actor.role not in ("supervisor", "admin"):
        statement = statement.where(
            (Ticket.assigned_agent_id == actor.id)
            | (Ticket.assigned_agent_id.is_(None))  # type: ignore[attr-defined]
        )
    return int(session.exec(statement).one())
