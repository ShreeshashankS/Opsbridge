"""Dashboard aggregates.

Read-only by design: nothing here mutates state. Queries are written against
indexed columns and are cheap enough to run per dashboard refresh at the scale
this application targets (thousands of tickets per day).
"""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import func
from sqlmodel import Session, select

from app.models.base import utcnow
from app.models.enums import (
    OPEN_STATUSES,
    PRIORITY_RANK,
    SLAStatus,
    TicketEventType,
    TicketStatus,
)
from app.models.ticket import Prediction, Ticket, TicketEvent
from app.schemas import (
    DayCount,
    IntentCount,
    PriorityCount,
    SlaPriorityBreakdown,
    SlaResponse,
    StatusCount,
    SummaryResponse,
)
from app.services import sla_service


def summary(session: Session, *, now: datetime | None = None) -> SummaryResponse:
    """Operational summary for the dashboard tiles."""
    now = now or utcnow()
    open_statuses = tuple(OPEN_STATUSES)

    total_tickets = int(session.exec(select(func.count()).select_from(Ticket)).one())

    open_tickets = int(
        session.exec(
            select(func.count()).select_from(Ticket).where(
                Ticket.status.in_(open_statuses)  # type: ignore[attr-defined]
            )
        ).one()
    )

    by_status = [
        StatusCount(status=TicketStatus(row[0]), count=int(row[1]))
        for row in session.exec(
            select(Ticket.status, func.count())
            .group_by(Ticket.status)
            .order_by(func.count().desc())  # type: ignore[attr-defined]
        ).all()
    ]

    by_priority = [
        PriorityCount(priority=row[0], count=int(row[1]))
        for row in session.exec(
            select(Ticket.priority, func.count()).group_by(Ticket.priority)
        ).all()
    ]
    by_priority.sort(key=lambda item: -PRIORITY_RANK.get(item.priority, 0))

    top_intents = [
        IntentCount(intent=str(row[0]), count=int(row[1]))
        for row in session.exec(
            select(Ticket.current_intent, func.count())
            .where(Ticket.current_intent.is_not(None))  # type: ignore[attr-defined]
            .group_by(Ticket.current_intent)
            .order_by(func.count().desc())  # type: ignore[attr-defined]
            .limit(10)
        ).all()
    ]

    # Average resolution time, in minutes, over tickets that have one.
    avg_seconds = session.exec(
        select(
            func.avg(
                func.extract("epoch", Ticket.resolved_at - Ticket.created_at)
            )
        ).where(Ticket.resolved_at.is_not(None))  # type: ignore[attr-defined]
    ).one()
    average_resolution_minutes = (
        round(float(avg_seconds) / 60.0, 1) if avg_seconds is not None else None
    )
    override_rate = _override_rate(session)
    unresolved_low_confidence = _unresolved_low_confidence(session, open_statuses)

    predictions_last_24h = int(
        session.exec(
            select(func.count())
            .select_from(Prediction)
            .where(Prediction.created_at >= now - timedelta(hours=24))
        ).one()
    )

    return SummaryResponse(
        total_tickets=total_tickets,
        open_tickets=open_tickets,
        unresolved_low_confidence=unresolved_low_confidence,
        by_status=by_status,
        by_priority=by_priority,
        top_intents=top_intents,
        volume_by_day=_volume_by_day(session, now),
        average_resolution_minutes=average_resolution_minutes,
        override_rate=override_rate,
        predictions_last_24h=predictions_last_24h,
        generated_at=now,
    )


def _volume_by_day(session: Session, now: datetime) -> list[DayCount]:
    """Ticket creation volume for the trailing 14 days.

    Days with no tickets are filled with zero so the x-axis is continuous —
    a gap in a time series reads as missing data, not as "nothing happened".
    """
    days = 14
    start = (now - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)

    bucket = func.date_trunc("day", Ticket.created_at)
    rows = session.exec(
        select(bucket, func.count())
        .where(Ticket.created_at >= start)
        .group_by(bucket)
        .order_by(bucket)
    ).all()

    counts = {
        (row[0].date().isoformat() if hasattr(row[0], "date") else str(row[0])[:10]): int(row[1])
        for row in rows
    }

    return [
        DayCount(
            date=(start + timedelta(days=offset)).date().isoformat(),
            count=counts.get((start + timedelta(days=offset)).date().isoformat(), 0),
        )
        for offset in range(days)
    ]


def _override_rate(session: Session) -> float:
    """Share of classified tickets that a human corrected.

    This is the honest measure of model fit in production: a model can score
    well on the held-out split and still be overridden constantly because the
    real ticket stream does not look like the benchmark.
    """
    classified = int(
        session.exec(
            select(func.count(func.distinct(Prediction.ticket_id))).select_from(Prediction)
        ).one()
    )
    if classified == 0:
        return 0.0

    overridden = int(
        session.exec(
            select(func.count(func.distinct(TicketEvent.ticket_id)))
            .select_from(TicketEvent)
            .where(TicketEvent.event_type == TicketEventType.PREDICTION_OVERRIDDEN.value)
        ).one()
    )
    return round(overridden / classified, 4)


def _unresolved_low_confidence(session: Session, open_statuses: tuple[str, ...]) -> int:
    """Open tickets whose model prediction was flagged low-confidence and which
    no human has reviewed yet.

    This is the number that matters operationally: it is the review backlog the
    "the model recommends, a human decides" rule creates.
    """
    overridden_subquery = (
        select(TicketEvent.ticket_id)
        .where(TicketEvent.event_type == TicketEventType.PREDICTION_OVERRIDDEN.value)
        .subquery()
    )

    low_confidence_tickets = (
        select(Prediction.ticket_id)
        .where(Prediction.is_low_confidence.is_(True))  # type: ignore[attr-defined]
        .subquery()
    )

    return int(
        session.exec(
            select(func.count())
            .select_from(Ticket)
            .where(
                Ticket.status.in_(open_statuses),  # type: ignore[attr-defined]
                Ticket.id.in_(select(low_confidence_tickets.c.ticket_id)),  # type: ignore[attr-defined]
                ~Ticket.id.in_(select(overridden_subquery.c.ticket_id)),  # type: ignore[attr-defined]
            )
        ).one()
    )


def sla_report(session: Session, *, now: datetime | None = None) -> SlaResponse:
    """SLA performance across open and closed tickets."""
    now = now or utcnow()
    policies = sla_service.get_policies(session)
    open_statuses = tuple(OPEN_STATUSES)

    open_rows = session.exec(
        select(Ticket).where(Ticket.status.in_(open_statuses))  # type: ignore[attr-defined]
    ).all()
    resolved_rows = session.exec(
        select(Ticket).where(Ticket.resolved_at.is_not(None))  # type: ignore[attr-defined]
    ).all()

    breached = 0
    at_risk = 0
    per_priority: dict[str, dict[str, int]] = {}

    for ticket in open_rows:
        state = sla_service.evaluate(ticket, now=now, policies=policies)
        bucket = per_priority.setdefault(
            ticket.priority, {"open": 0, "breached": 0, "at_risk": 0, "met": 0}
        )
        bucket["open"] += 1
        if state.status is SLAStatus.BREACHED:
            breached += 1
            bucket["breached"] += 1
        elif state.status is SLAStatus.AT_RISK:
            at_risk += 1
            bucket["at_risk"] += 1

    met = 0
    breached_closed = 0
    for ticket in resolved_rows:
        state = sla_service.evaluate(ticket, now=now, policies=policies)
        bucket = per_priority.setdefault(
            ticket.priority, {"open": 0, "breached": 0, "at_risk": 0, "met": 0}
        )
        if state.status is SLAStatus.MET:
            met += 1
            bucket["met"] += 1
        else:
            breached_closed += 1

    decided = met + breached_closed
    compliance_rate = round(met / decided, 4) if decided else 0.0

    breakdown = [
        SlaPriorityBreakdown(
            priority=priority,  # type: ignore[arg-type]
            open_tickets=counts["open"],
            breached=counts["breached"],
            at_risk=counts["at_risk"],
            compliance_rate=(
                round(counts["met"] / (counts["met"] + counts["breached"]), 4)
                if (counts["met"] + counts["breached"])
                else 0.0
            ),
        )
        for priority, counts in sorted(
            per_priority.items(), key=lambda item: -PRIORITY_RANK.get(item[0], 0)
        )
    ]

    return SlaResponse(
        open_tickets=len(open_rows),
        breached_tickets=breached,
        at_risk_tickets=at_risk,
        met_tickets=met,
        compliance_rate=compliance_rate,
        by_priority=breakdown,
        generated_at=now,
    )
