"""SLA evaluation boundaries.

Risk is computed from the clock, so the interesting cases are the edges: an
off-by-one at the at-risk threshold silently mislabels the dashboard.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.models.enums import Priority, SLAStatus, TicketStatus
from app.models.ops import SlaPolicy
from app.models.ticket import Ticket
from app.services import sla_service

CREATED = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


def policies() -> dict[str, SlaPolicy]:
    return {
        Priority.URGENT.value: SlaPolicy(
            priority=Priority.URGENT.value,
            response_deadline_minutes=60,
            at_risk_fraction=0.25,
        ),
        Priority.MEDIUM.value: SlaPolicy(
            priority=Priority.MEDIUM.value,
            response_deadline_minutes=1440,
            at_risk_fraction=0.25,
        ),
    }


def ticket_at(
    *,
    priority: str = Priority.URGENT.value,
    deadline_offset_minutes: int = 60,
    status: str = TicketStatus.TRIAGED.value,
    resolved_offset_minutes: int | None = None,
) -> Ticket:
    return Ticket(
        customer_id="cust-1",
        subject="Test",
        description="Test",
        priority=priority,
        status=status,
        sla_deadline=CREATED + timedelta(minutes=deadline_offset_minutes),
        created_at=CREATED,
        updated_at=CREATED,
        resolved_at=(
            CREATED + timedelta(minutes=resolved_offset_minutes)
            if resolved_offset_minutes is not None
            else None
        ),
    )


def test_compute_deadline_uses_the_priority_policy() -> None:
    deadline = sla_service.compute_deadline(CREATED, Priority.URGENT.value, policies())
    assert deadline == CREATED + timedelta(minutes=60)


def test_compute_deadline_falls_back_when_no_policy_row_exists() -> None:
    deadline = sla_service.compute_deadline(CREATED, Priority.HIGH.value, {})
    # Fallback high window is 240 minutes.
    assert deadline == CREATED + timedelta(minutes=240)


def test_on_track_while_comfortably_inside_the_window() -> None:
    ticket = ticket_at()
    now = CREATED + timedelta(minutes=30)  # 30 of 60 left, above the 15-minute edge

    assert sla_service.evaluate(ticket, now=now, policies=policies()).status is SLAStatus.ON_TRACK


def test_at_risk_enters_at_the_fraction_boundary() -> None:
    ticket = ticket_at()
    # Exactly 15 minutes left: 25% of a 60-minute window.
    now = CREATED + timedelta(minutes=45)

    state = sla_service.evaluate(ticket, now=now, policies=policies())

    assert state.status is SLAStatus.AT_RISK
    assert state.minutes_remaining == 15


def test_one_minute_earlier_is_still_on_track() -> None:
    ticket = ticket_at()
    now = CREATED + timedelta(minutes=44)

    assert sla_service.evaluate(ticket, now=now, policies=policies()).status is SLAStatus.ON_TRACK


def test_breached_once_the_deadline_passes() -> None:
    ticket = ticket_at()
    now = CREATED + timedelta(minutes=61)

    state = sla_service.evaluate(ticket, now=now, policies=policies())

    assert state.status is SLAStatus.BREACHED
    assert state.minutes_remaining == -1


def test_breach_at_exactly_the_deadline() -> None:
    """At the deadline there is no time left, so it counts as breached."""
    ticket = ticket_at()
    now = CREATED + timedelta(minutes=60)

    assert sla_service.evaluate(ticket, now=now, policies=policies()).status is SLAStatus.BREACHED


def test_resolved_inside_the_window_is_met() -> None:
    ticket = ticket_at(resolved_offset_minutes=45, status=TicketStatus.RESOLVED.value)
    now = CREATED + timedelta(hours=5)

    assert sla_service.evaluate(ticket, now=now, policies=policies()).status is SLAStatus.MET


def test_resolved_after_the_deadline_is_a_breach_even_if_closed_later() -> None:
    ticket = ticket_at(resolved_offset_minutes=90, status=TicketStatus.RESOLVED.value)
    now = CREATED + timedelta(hours=5)

    assert sla_service.evaluate(ticket, now=now, policies=policies()).status is SLAStatus.BREACHED


def test_evaluate_is_pure_with_respect_to_the_ticket() -> None:
    ticket = ticket_at()
    before = (ticket.status, ticket.priority, ticket.sla_deadline)

    sla_service.evaluate(ticket, now=CREATED + timedelta(minutes=50), policies=policies())

    assert (ticket.status, ticket.priority, ticket.sla_deadline) == before


@pytest.mark.parametrize(
    ("minutes_left", "expected"),
    [
        (31, SLAStatus.ON_TRACK),
        (15, SLAStatus.AT_RISK),
        (1, SLAStatus.AT_RISK),
        (0, SLAStatus.BREACHED),
    ],
)
def test_boundary_matrix(minutes_left: int, expected: SLAStatus) -> None:
    ticket = ticket_at()
    now = CREATED + timedelta(minutes=60 - minutes_left)

    assert sla_service.evaluate(ticket, now=now, policies=policies()).status is expected
