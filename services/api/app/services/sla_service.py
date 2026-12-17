"""SLA evaluation.

Risk is computed on read rather than stored as a column. A stored flag goes
stale the moment the clock moves past a deadline and nothing has run to update
it; deriving it from `now` means the dashboard is never wrong, only the
historical audit trail needs a job — which `sweep_breaches` provides.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from sqlmodel import Session, select

from app.models.base import utcnow
from app.models.enums import OPEN_STATUSES, SLAStatus, TicketEventType, TicketStatus
from app.models.ops import SlaPolicy
from app.models.ticket import Ticket, TicketEvent
from app.schemas import SlaState

logger = logging.getLogger(__name__)

# Used when the policy table is empty, so a fresh database still produces usable
# deadlines. `make seed` installs the same values as rows.
FALLBACK_POLICIES: dict[str, tuple[int, float]] = {
    "urgent": (60, 0.25),
    "high": (240, 0.25),
    "medium": (1440, 0.25),
    "low": (4320, 0.30),
}


def get_policies(session: Session) -> dict[str, SlaPolicy]:
    """All SLA policies keyed by priority.

    Four rows; querying them per request costs less than the cache invalidation
    logic that would be needed to keep a copy in memory correct.
    """
    policies = session.exec(select(SlaPolicy)).all()
    return {policy.priority: policy for policy in policies}


def window_for(priority: str, policies: dict[str, SlaPolicy]) -> tuple[int, float]:
    """Return (deadline_minutes, at_risk_fraction) for a priority."""
    policy = policies.get(priority)
    if policy is not None:
        return policy.response_deadline_minutes, policy.at_risk_fraction
    return FALLBACK_POLICIES.get(priority, FALLBACK_POLICIES["medium"])


def compute_deadline(
    created_at: datetime,
    priority: str,
    policies: dict[str, SlaPolicy],
) -> datetime:
    minutes, _ = window_for(priority, policies)
    return created_at + timedelta(minutes=minutes)


def evaluate(
    ticket: Ticket,
    *,
    now: datetime | None = None,
    policies: dict[str, SlaPolicy] | None = None,
) -> SlaState:
    """Compute the SLA state for a ticket."""
    now = now or utcnow()
    policies = policies or {}

    deadline = ticket.sla_deadline
    window_minutes, at_risk_fraction = window_for(ticket.priority, policies)
    remaining = deadline - now
    minutes_remaining = int(remaining.total_seconds() // 60)

    if ticket.resolved_at is not None:
        status = SLAStatus.MET if ticket.resolved_at <= deadline else SLAStatus.BREACHED
    elif ticket.status == TicketStatus.CLOSED.value:
        # Closed without a recorded resolution time — treat as met if it closed
        # inside the window, otherwise breached.
        status = SLAStatus.MET if now <= deadline else SLAStatus.BREACHED
    elif remaining.total_seconds() <= 0:
        status = SLAStatus.BREACHED
    elif remaining <= timedelta(minutes=window_minutes * at_risk_fraction):
        status = SLAStatus.AT_RISK
    else:
        status = SLAStatus.ON_TRACK

    return SlaState(
        status=status,
        deadline=deadline,
        minutes_remaining=minutes_remaining,
        policy_minutes=window_minutes,
    )


def sweep_breaches(session: Session, *, now: datetime | None = None) -> list[Ticket]:
    """Record an `sla_breached` event for every open ticket past its deadline.

    Idempotent: a ticket that already has a breach event is skipped, so the job
    can run every few minutes without filling the audit trail with duplicates.
    """
    now = now or utcnow()

    already_recorded = set(
        session.exec(
            select(TicketEvent.ticket_id).where(
                TicketEvent.event_type == TicketEventType.SLA_BREACHED.value
            )
        ).all()
    )

    overdue = session.exec(
        select(Ticket).where(
            Ticket.sla_deadline < now,
            Ticket.status.in_(tuple(OPEN_STATUSES)),  # type: ignore[attr-defined]
        )
    ).all()

    newly_breached: list[Ticket] = []
    for ticket in overdue:
        if ticket.id in already_recorded:
            continue
        minutes_over = int((now - ticket.sla_deadline).total_seconds() // 60)
        session.add(
            TicketEvent(
                ticket_id=ticket.id,
                event_type=TicketEventType.SLA_BREACHED,
                payload={
                    "sla_deadline": ticket.sla_deadline.isoformat(),
                    "minutes_overdue": minutes_over,
                    "priority": ticket.priority,
                },
            )
        )
        newly_breached.append(ticket)
        logger.warning(
            "SLA breach recorded",
            extra={"ticket_id": str(ticket.id), "minutes_overdue": minutes_over},
        )

    if newly_breached:
        session.commit()

    return newly_breached
