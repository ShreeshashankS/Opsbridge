"""Seed the database with users, SLA policies and a realistic ticket backlog.

Idempotent: running it twice does not duplicate users or tickets. Use
`--reset-tickets` to replace the demo backlog.

    python -m scripts.seed
    python -m scripts.seed --tickets 300
"""

from __future__ import annotations

import argparse
import random
import sys
from datetime import timedelta

from sqlmodel import Session, select

from app.core.config import settings
from app.db import get_engine
from app.models.base import utcnow
from app.models.enums import (
    Priority,
    TicketEventType,
    TicketStatus,
    UserRole,
)
from app.models.ops import SlaPolicy
from app.models.ticket import Prediction, Ticket, TicketEvent
from app.models.user import User
from app.services import auth_service, sla_service

# A small corpus of realistic fintech messages, keyed by intent. Large enough to
# make the dashboard look like a real queue without pretending to be a dataset.
MESSAGES: dict[str, list[str]] = {
    "lost_or_stolen_card": [
        "I lost my card last night and I need it blocked immediately.",
        "My wallet was stolen. Please freeze the card that is on my account.",
    ],
    "compromised_card": [
        "There are payments on my card I never made. Someone has my details.",
        "I think my card has been cloned, there are charges from another country.",
    ],
    "declined_card_payment": [
        "My card was declined at the supermarket even though I have funds.",
        "Payment declined online twice today, no idea why.",
    ],
    "card_arrival": [
        "I ordered a replacement card a week ago and it still has not arrived.",
        "When will my new card be delivered? It has been ten days.",
    ],
    "card_not_working": [
        "My card does not work in any cash machine.",
        "Chip and PIN fails every time at the till.",
    ],
    "passcode_forgotten": [
        "I forgot my app passcode and I am locked out.",
        "I cannot remember the PIN for my account app.",
    ],
    "failed_transfer": [
        "I sent money to my landlord and the transfer failed but the money left.",
        "My transfer to a friend shows as failed, where is the money?",
    ],
    "pending_transfer": [
        "My transfer has been pending for two days now.",
        "Money sent on Monday still says pending.",
    ],
    "transfer_not_received_by_recipient": [
        "The recipient says they never got the money I sent.",
        "My rent transfer shows completed but my landlord has nothing.",
    ],
    "transaction_charged_twice": [
        "I was charged twice for the same coffee this morning.",
        "There are two identical charges on my statement from the same shop.",
    ],
    "cash_withdrawal_not_recognised": [
        "There is a cash withdrawal on my account I did not make.",
        "I do not recognise a 200 withdrawal from yesterday.",
    ],
    "top_up_failed": [
        "My top up failed three times but the money left my bank account.",
        "I tried to top up and got an error, but the balance did not change.",
    ],
    "top_up_limits": [
        "Why is there a limit on how much I can top up?",
        "I need to raise my top up limit, how do I do that?",
    ],
    "exchange_rate": [
        "What exchange rate are you using for euros today?",
        "The rate on my statement looks worse than the one in the app.",
    ],
    "exchange_via_app": [
        "How do I exchange currency in the app?",
        "I cannot find the currency exchange option.",
    ],
    "unable_to_verify_identity": [
        "The app will not let me verify my identity, it keeps failing.",
        "Identity check rejected my passport photo twice.",
    ],
    "verify_source_of_funds": [
        "I have been asked for proof of where my money came from.",
        "Why do you need documents about my salary?",
    ],
    "edit_personal_details": [
        "I need to change the phone number on my account.",
        "My address has changed, how do I update it?",
    ],
    "card_delivery_estimate": [
        "How long does delivery take for a new card?",
        "What is the expected delivery time for a replacement card?",
    ],
    "beneficiary_not_allowed": [
        "I cannot add a new payee, the app says it is not allowed.",
        "Adding a beneficiary fails with an error every time.",
    ],
    "request_refund": [
        "I would like a refund for a payment I made by mistake.",
        "Can I get a refund for the duplicate charge?",
    ],
    "refund_not_showing_up": [
        "The merchant refunded me a week ago and it is not on my balance.",
        "Refund confirmed by the shop but nothing in my account.",
    ],
    "terminate_account": [
        "I want to close my account.",
        "Please tell me how to terminate my account and get my balance back.",
    ],
    "change_pin": [
        "How do I change my card PIN?",
        "I need a new PIN for my card.",
    ],
    "automatic_top_up": [
        "How do I turn on automatic top up?",
        "My automatic top up did not run this month.",
    ],
}


def _ensure_sla_policies(session: Session) -> None:
    existing = {row.priority for row in session.exec(select(SlaPolicy)).all()}
    defaults = {
        Priority.URGENT.value: (60, 0.25, "First response within 1 hour"),
        Priority.HIGH.value: (240, 0.25, "First response within 4 hours"),
        Priority.MEDIUM.value: (1440, 0.25, "First response within 1 business day"),
        Priority.LOW.value: (4320, 0.30, "First response within 3 business days"),
    }

    for priority, (minutes, fraction, description) in defaults.items():
        if priority in existing:
            continue
        session.add(
            SlaPolicy(
                priority=priority,
                response_deadline_minutes=minutes,
                at_risk_fraction=fraction,
                description=description,
            )
        )
    session.commit()


def _ensure_user(
    session: Session, *, name: str, email: str, password: str, role: str
) -> User:
    existing = auth_service.get_user_by_email(session, email)
    if existing is not None:
        return existing
    return auth_service.create_user(
        session, name=name, email=email, password=password, role=role
    )


AGENT_NAMES = ["Priya Raman", "Tom Okonkwo", "Sofia Almeida", "Daniel Kim"]


def _ensure_agents(session: Session, count: int = 4) -> list[User]:
    agents: list[User] = []
    for index, name in enumerate(AGENT_NAMES[:count]):
        email = f"agent{index + 1}@opsbridge.dev" if index else settings.seed_agent_email
        agents.append(
            _ensure_user(
                session,
                name=name,
                email=email,
                password=settings.seed_agent_password,
                role=UserRole.AGENT.value,
            )
        )
    return agents


def _generate_tickets(
    session: Session, *, count: int, agents: list[User], rng: random.Random
) -> None:
    now = utcnow()
    policies = sla_service.get_policies(session)
    intents = list(MESSAGES)

    for _ in range(count):
        intent = rng.choice(intents)
        message = rng.choice(MESSAGES[intent])
        created_at = now - timedelta(minutes=rng.randint(10, 60 * 24 * 6))

        priority = rng.choices(
            [Priority.LOW, Priority.MEDIUM, Priority.HIGH, Priority.URGENT],
            weights=[25, 45, 21, 9],
        )[0]

        status = rng.choices(
            [
                TicketStatus.NEW,
                TicketStatus.TRIAGED,
                TicketStatus.ASSIGNED,
                TicketStatus.IN_PROGRESS,
                TicketStatus.WAITING_CUSTOMER,
                TicketStatus.RESOLVED,
                TicketStatus.CLOSED,
            ],
            weights=[12, 15, 18, 15, 8, 20, 12],
        )[0]

        agent = rng.choice(agents) if status not in (
            TicketStatus.NEW,
            TicketStatus.TRIAGED,
        ) else None

        ticket = Ticket(
            customer_id=f"cust-{rng.randint(1000, 9999)}",
            subject=message.split(".")[0][:200],
            description=message,
            priority=priority.value,
            status=status.value,
            ai_suggested_priority=priority.value,
            priority_source="model",
            current_intent=intent,
            assigned_agent_id=agent.id if agent else None,
            source=rng.choice(["api", "crm"]),
            sla_deadline=sla_service.compute_deadline(created_at, priority.value, policies),
            created_at=created_at,
            updated_at=created_at,
        )

        resolved = status in (TicketStatus.RESOLVED, TicketStatus.CLOSED)
        if resolved:
            # Mostly inside the window, occasionally not: that mix is what makes
            # the SLA compliance figure look like a real one.
            within = rng.random() < 0.86
            window = (ticket.sla_deadline - created_at).total_seconds()
            factor = rng.uniform(0.2, 0.95) if within else rng.uniform(1.1, 3.0)
            ticket.resolved_at = created_at + timedelta(seconds=window * factor)
            ticket.first_response_at = created_at + timedelta(
                minutes=rng.randint(5, max(6, int(window // 120)))
            )
        elif status in (TicketStatus.IN_PROGRESS, TicketStatus.WAITING_CUSTOMER):
            ticket.first_response_at = created_at + timedelta(minutes=rng.randint(5, 120))

        session.add(ticket)
        session.flush()

        session.add(
            TicketEvent(
                ticket_id=ticket.id,
                event_type=TicketEventType.CREATED,
                payload={"subject": ticket.subject, "source": ticket.source},
            )
        )

        confidence = rng.uniform(0.30, 0.95)
        low = confidence < settings.confidence_threshold
        session.add(
            Prediction(
                ticket_id=ticket.id,
                predicted_intent=intent,
                confidence=round(confidence, 4),
                is_low_confidence=low,
                model_version="seed-v0",
            )
        )

        # A realistic share of tickets have been corrected by a human.
        if rng.random() < 0.18:
            corrected = rng.choice(intents)
            session.add(
                TicketEvent(
                    ticket_id=ticket.id,
                    actor_id=agent.id if agent else None,
                    event_type=TicketEventType.PREDICTION_OVERRIDDEN,
                    payload={
                        "predicted_intent": intent,
                        "corrected_intent": corrected,
                        "predicted_confidence": round(confidence, 4),
                        "reason": "Reviewed against customer account",
                    },
                )
            )
            ticket.current_intent = corrected

    session.commit()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Seed the OpsBridge database")
    parser.add_argument(
        "--tickets", type=int, default=120, help="Number of demo tickets to create"
    )
    parser.add_argument(
        "--reset-tickets",
        action="store_true",
        help="Delete existing demo tickets before creating new ones",
    )
    parser.add_argument("--seed", type=int, default=20261215, help="RNG seed")
    args = parser.parse_args(argv)

    rng = random.Random(args.seed)

    with Session(get_engine()) as session:
        _ensure_sla_policies(session)

        admin = _ensure_user(
            session,
            name="Admin User",
            email=settings.seed_admin_email,
            password=settings.seed_admin_password,
            role=UserRole.ADMIN.value,
        )
        supervisor = _ensure_user(
            session,
            name="Sam Whitfield",
            email=settings.seed_supervisor_email,
            password=settings.seed_supervisor_password,
            role=UserRole.SUPERVISOR.value,
        )
        agents = _ensure_agents(session)

        print("Users ready:")
        for user, password in [
            (admin, settings.seed_admin_password),
            (supervisor, settings.seed_supervisor_password),
            (agents[0], settings.seed_agent_password),
        ]:
            print(f"  {user.role:<11} {user.email:<32} {password}")
        first_agent_email = agents[0].email.rsplit("@", 1)[-1]
        print(
            f"  agent       agent2..{len(agents)}@{first_agent_email}"
            f"        {settings.seed_agent_password}"
        )

        if args.reset_tickets:
            for ticket in session.exec(select(Ticket)).all():
                session.delete(ticket)
            session.commit()
            print("Removed existing tickets")

        existing_tickets = session.exec(select(Ticket)).all()
        if existing_tickets:
            print(
                f"Database already has {len(existing_tickets)} tickets; "
                "skipping generation (use --reset-tickets to replace them)"
            )
            return 0

        _generate_tickets(session, count=args.tickets, agents=agents, rng=rng)
        print(f"Created {args.tickets} demo tickets")

    return 0


if __name__ == "__main__":
    sys.exit(main())
