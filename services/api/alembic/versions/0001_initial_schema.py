"""Initial schema: users, tickets, predictions, events, assignments, SLA policies, integration events.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-15
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UUID = postgresql.UUID(as_uuid=True)


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("role", sa.String(20), nullable=False),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "role IN ('agent', 'supervisor', 'admin')", name="ck_users_role"
        ),
    )
    op.create_index("ix_users_email", "users", ["email"], unique=True)
    op.create_index("ix_users_role", "users", ["role"])

    op.create_table(
        "tickets",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("customer_id", sa.String(64), nullable=False),
        sa.Column("subject", sa.String(255), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("priority", sa.String(20), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("ai_suggested_priority", sa.String(20), nullable=True),
        sa.Column(
            "priority_source",
            sa.String(20),
            nullable=False,
            server_default="provisional",
        ),
        sa.Column("current_intent", sa.String(100), nullable=True),
        sa.Column(
            "assigned_agent_id",
            UUID,
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("source", sa.String(40), nullable=False, server_default="api"),
        sa.Column("external_ref", sa.String(128), nullable=True),
        sa.Column("sla_deadline", sa.DateTime(timezone=True), nullable=False),
        sa.Column("first_response_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "priority IN ('low', 'medium', 'high', 'urgent')", name="ck_tickets_priority"
        ),
        sa.CheckConstraint(
            "status IN ('new', 'triaged', 'assigned', 'in_progress', "
            "'waiting_customer', 'resolved', 'closed')",
            name="ck_tickets_status",
        ),
    )
    op.create_index("ix_tickets_customer_id", "tickets", ["customer_id"])
    op.create_index("ix_tickets_priority", "tickets", ["priority"])
    op.create_index("ix_tickets_status", "tickets", ["status"])
    op.create_index("ix_tickets_assigned_agent_id", "tickets", ["assigned_agent_id"])
    op.create_index("ix_tickets_external_ref", "tickets", ["external_ref"], unique=True)
    op.create_index(
        "ix_tickets_status_created_at", "tickets", ["status", "created_at"]
    )
    op.create_index("ix_tickets_open_sla", "tickets", ["status", "sla_deadline"])
    op.create_index("ix_tickets_intent", "tickets", ["current_intent"])

    op.create_table(
        "predictions",
        sa.Column("id", UUID, primary_key=True),
        sa.Column(
            "ticket_id",
            UUID,
            sa.ForeignKey("tickets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("predicted_intent", sa.String(100), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("runner_up_intent", sa.String(100), nullable=True),
        sa.Column("runner_up_confidence", sa.Float(), nullable=True),
        sa.Column(
            "is_low_confidence",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("model_version", sa.String(64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint(
            "ticket_id", "model_version", name="uq_predictions_ticket_model"
        ),
    )
    op.create_index("ix_predictions_ticket_id", "predictions", ["ticket_id"])
    op.create_index("ix_predictions_intent", "predictions", ["predicted_intent"])

    op.create_table(
        "ticket_events",
        sa.Column("id", UUID, primary_key=True),
        sa.Column(
            "ticket_id",
            UUID,
            sa.ForeignKey("tickets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "actor_id",
            UUID,
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("event_type", sa.String(40), nullable=False),
        sa.Column(
            "payload",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_index("ix_ticket_events_event_type", "ticket_events", ["event_type"])
    op.create_index(
        "ix_ticket_events_ticket_created", "ticket_events", ["ticket_id", "created_at"]
    )

    op.create_table(
        "assignments",
        sa.Column("id", UUID, primary_key=True),
        sa.Column(
            "ticket_id",
            UUID,
            sa.ForeignKey("tickets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "agent_id",
            UUID,
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "assigned_by_id",
            UUID,
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "assigned_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("unassigned_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_assignments_ticket_id", "assignments", ["ticket_id"])
    op.create_index("ix_assignments_agent_id", "assignments", ["agent_id"])
    op.create_index(
        "ix_assignments_ticket_assigned_at", "assignments", ["ticket_id", "assigned_at"]
    )

    op.create_table(
        "sla_policies",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("priority", sa.String(20), nullable=False),
        sa.Column("response_deadline_minutes", sa.Integer(), nullable=False),
        sa.Column(
            "at_risk_fraction", sa.Float(), nullable=False, server_default=sa.text("0.25")
        ),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "priority IN ('low', 'medium', 'high', 'urgent')",
            name="ck_sla_policies_priority",
        ),
    )
    op.create_index("ix_sla_policies_priority", "sla_policies", ["priority"], unique=True)

    op.create_table(
        "integration_events",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("external_event_id", sa.String(128), nullable=False),
        sa.Column("source", sa.String(40), nullable=False),
        sa.Column("event_type", sa.String(60), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column(
            "payload",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column(
            "ticket_id",
            UUID,
            sa.ForeignKey("tickets.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "received_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('received', 'processed', 'failed')",
            name="ck_integration_events_status",
        ),
    )
    op.create_index(
        "ix_integration_events_external_event_id",
        "integration_events",
        ["external_event_id"],
        unique=True,
    )
    op.create_index(
        "ix_integration_events_status", "integration_events", ["status", "received_at"]
    )

    # Reference data. Deadlines are the operational contract with customers, so
    # they ship with the schema rather than depending on someone remembering to
    # run the seed script.
    op.execute(
        """
        INSERT INTO sla_policies (id, priority, response_deadline_minutes, at_risk_fraction, description)
        VALUES
            (gen_random_uuid(), 'urgent', 60,    0.25, 'First response within 1 hour'),
            (gen_random_uuid(), 'high',   240,   0.25, 'First response within 4 hours'),
            (gen_random_uuid(), 'medium', 1440,  0.25, 'First response within 1 business day'),
            (gen_random_uuid(), 'low',    4320,  0.30, 'First response within 3 business days')
        """
    )


def downgrade() -> None:
    op.drop_index("ix_integration_events_status", table_name="integration_events")
    op.drop_index(
        "ix_integration_events_external_event_id", table_name="integration_events"
    )
    op.drop_table("integration_events")

    op.drop_index("ix_sla_policies_priority", table_name="sla_policies")
    op.drop_table("sla_policies")

    op.drop_index("ix_assignments_ticket_assigned_at", table_name="assignments")
    op.drop_index("ix_assignments_agent_id", table_name="assignments")
    op.drop_index("ix_assignments_ticket_id", table_name="assignments")
    op.drop_table("assignments")

    op.drop_index("ix_ticket_events_ticket_created", table_name="ticket_events")
    op.drop_index("ix_ticket_events_event_type", table_name="ticket_events")
    op.drop_table("ticket_events")

    op.drop_index("ix_predictions_intent", table_name="predictions")
    op.drop_index("ix_predictions_ticket_id", table_name="predictions")
    op.drop_table("predictions")

    op.drop_index("ix_tickets_intent", table_name="tickets")
    op.drop_index("ix_tickets_open_sla", table_name="tickets")
    op.drop_index("ix_tickets_status_created_at", table_name="tickets")
    op.drop_index("ix_tickets_external_ref", table_name="tickets")
    op.drop_index("ix_tickets_assigned_agent_id", table_name="tickets")
    op.drop_index("ix_tickets_status", table_name="tickets")
    op.drop_index("ix_tickets_priority", table_name="tickets")
    op.drop_index("ix_tickets_customer_id", table_name="tickets")
    op.drop_table("tickets")

    op.drop_index("ix_users_role", table_name="users")
    op.drop_index("ix_users_email", table_name="users")
    op.drop_table("users")
