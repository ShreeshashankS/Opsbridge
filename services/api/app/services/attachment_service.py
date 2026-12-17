"""Attachment upload and retrieval.

The bytes go to the storage backend; the metadata goes to the database; the
audit trail records that it happened. Keeping those three in this order matters:
the row is written only after the object is stored, so a failed upload never
leaves a database record pointing at a file that does not exist.
"""

from __future__ import annotations

import logging
import uuid

from sqlmodel import Session, select

from app.core.permissions import can_act_on_ticket, can_view_ticket
from app.integrations.storage import (
    AttachmentRejected,
    build_key,
    get_storage,
    validate_upload,
)
from app.models.enums import TicketEventType
from app.models.ticket import Ticket, TicketAttachment, TicketEvent
from app.models.user import User

logger = logging.getLogger(__name__)


class AttachmentNotFound(LookupError):
    pass


class AttachmentForbidden(PermissionError):
    pass


def add_attachment(
    session: Session,
    ticket: Ticket,
    *,
    actor: User,
    filename: str,
    content_type: str,
    data: bytes,
) -> TicketAttachment:
    """Validate, store, then record. Raises AttachmentRejected on bad input."""
    if not can_act_on_ticket(actor, ticket):
        raise AttachmentForbidden("You cannot add attachments to this ticket")

    validate_upload(filename, content_type, len(data))

    storage = get_storage()
    key = build_key(ticket.id, filename)
    stored = storage.put(key, data, content_type)

    attachment = TicketAttachment(
        ticket_id=ticket.id,
        filename=filename,
        content_type=content_type,
        size_bytes=stored.size_bytes,
        storage_key=stored.key,
        storage_backend=storage.name,
        uploaded_by_id=actor.id,
    )
    session.add(attachment)
    session.flush()  # assign the id so the audit event can reference it

    session.add(
        TicketEvent(
            ticket_id=ticket.id,
            actor_id=actor.id,
            event_type=TicketEventType.ATTACHMENT_ADDED,
            # The filename is customer-supplied data and may contain a person's
            # name, so the audit trail records the fact and the size, not the
            # name. The metadata row holds what was actually stored.
            payload={
                "attachment_id": str(attachment.id),
                "content_type": content_type,
                "size_bytes": stored.size_bytes,
            },
        )
    )
    session.commit()
    session.refresh(attachment)

    logger.info(
        "Attachment stored",
        extra={
            "ticket_id": str(ticket.id),
            "attachment_id": str(attachment.id),
            "size_bytes": stored.size_bytes,
        },
    )
    return attachment


def list_attachments(session: Session, ticket: Ticket, *, actor: User) -> list[TicketAttachment]:
    if not can_view_ticket(actor, ticket):
        raise AttachmentForbidden("You do not have access to this ticket")

    return list(
        session.exec(
            select(TicketAttachment)
            .where(TicketAttachment.ticket_id == ticket.id)
            .order_by(TicketAttachment.created_at.asc())  # type: ignore[attr-defined]
        ).all()
    )


def get_attachment(
    session: Session, ticket: Ticket, attachment_id: uuid.UUID, *, actor: User
) -> TicketAttachment:
    if not can_view_ticket(actor, ticket):
        raise AttachmentForbidden("You do not have access to this ticket")

    attachment = session.get(TicketAttachment, attachment_id)
    if attachment is None or attachment.ticket_id != ticket.id:
        # Also 404 for an attachment belonging to another ticket: revealing that
        # an id exists elsewhere is an information leak with no upside.
        raise AttachmentNotFound(f"Attachment {attachment_id} not found")

    return attachment


__all__ = [
    "AttachmentForbidden",
    "AttachmentNotFound",
    "AttachmentRejected",
    "add_attachment",
    "get_attachment",
    "list_attachments",
]
