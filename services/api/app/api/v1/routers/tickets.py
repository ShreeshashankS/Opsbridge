"""Ticket endpoints."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, File, HTTPException, Query, Response, UploadFile, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from app.api.deps import CurrentUser, SessionDep
from app.core.config import settings
from app.core.permissions import Permission, has_permission
from app.integrations.storage import MAX_ATTACHMENT_BYTES, get_storage
from app.models.base import utcnow
from app.models.enums import Priority, TicketStatus
from app.schemas import (
    AssignRequest,
    AttachmentRead,
    FeedbackRequest,
    Page,
    TicketCreate,
    TicketDetail,
    TicketEventRead,
    TicketRead,
    TicketUpdate,
)
from app.services import attachment_service, classification_service, sla_service, ticket_service

router = APIRouter(prefix="/tickets", tags=["tickets"])


def _not_found(exc: Exception) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))


def _forbidden(exc: Exception) -> HTTPException:
    return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))


def _unprocessable(exc: Exception) -> HTTPException:
    return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc))


@router.post(
    "",
    response_model=TicketRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a ticket",
)
def create_ticket(
    session: SessionDep,
    user: CurrentUser,
    payload: TicketCreate,
    response: Response,
) -> TicketRead:
    """Create a ticket and queue it for classification.

    Classification is asynchronous in the normal configuration, so the response
    shows the ticket in `new` with a provisional priority. Poll the detail
    endpoint (or watch the dashboard) to see the model's recommendation land.
    """
    if not has_permission(user, Permission.TICKETS_CREATE):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your role is not permitted to create tickets",
        )

    ticket = ticket_service.create_ticket(
        session,
        customer_id=payload.customer_id,
        subject=payload.subject,
        description=payload.description,
        priority=payload.priority.value if payload.priority else None,
        source=payload.source,
        actor_id=user.id,
    )

    classification_service.enqueue_or_run(
        session, ticket.id, inline=settings.classify_inline
    )

    if settings.classify_inline:
        session.refresh(ticket)
    else:
        response.status_code = status.HTTP_202_ACCEPTED

    return ticket_service.serialize(ticket, policies=sla_service.get_policies(session))


@router.get("", response_model=Page[TicketRead], summary="List and filter tickets")
def list_tickets(
    session: SessionDep,
    user: CurrentUser,
    status_filter: Annotated[
        list[TicketStatus] | None, Query(alias="status", description="Repeatable")
    ] = None,
    priority: Annotated[list[Priority] | None, Query(description="Repeatable")] = None,
    intent: Annotated[str | None, Query(max_length=100)] = None,
    assigned_agent_id: Annotated[uuid.UUID | None, Query()] = None,
    unassigned: Annotated[bool, Query(description="Only tickets with no owner")] = False,
    sla_status: Annotated[
        str | None, Query(pattern="^(breached|at_risk|on_track|met|open)$")
    ] = None,
    search: Annotated[str | None, Query(max_length=200)] = None,
    sort: Annotated[
        str, Query(pattern="^-?(created_at|updated_at|sla_deadline|priority|status)$")
    ] = "-created_at",
    limit: Annotated[int, Query(ge=1, le=200)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[TicketRead]:
    """Paginated ticket list.

    Agents see their own tickets and the unassigned queue; supervisors and
    admins see everything. That scoping is applied in the query, so `total`
    always matches what the caller is allowed to see.
    """
    try:
        tickets, total = ticket_service.list_tickets(
            session,
            actor=user,
            status=[s.value for s in status_filter] if status_filter else None,
            priority=[p.value for p in priority] if priority else None,
            intent=intent,
            assigned_agent_id=assigned_agent_id,
            unassigned_only=unassigned,
            sla_status=sla_status,
            search=search,
            sort=sort,
            limit=limit,
            offset=offset,
        )
    except ticket_service.ValidationError as exc:
        raise _unprocessable(exc) from exc

    policies = sla_service.get_policies(session)
    now = utcnow()

    return Page[TicketRead](
        items=[ticket_service.serialize(t, policies=policies, now=now) for t in tickets],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{ticket_id}", response_model=TicketDetail, summary="Ticket detail")
def get_ticket(
    session: SessionDep,
    user: CurrentUser,
    ticket_id: uuid.UUID,
) -> TicketDetail:
    """Ticket with its latest prediction and the full audit trail."""
    try:
        ticket = ticket_service.get_ticket_for_user(session, ticket_id, user)
    except ticket_service.TicketNotFoundError as exc:
        raise _not_found(exc) from exc
    except ticket_service.PermissionDeniedError as exc:
        raise _forbidden(exc) from exc

    return ticket_service.serialize_detail(
        session, ticket, policies=sla_service.get_policies(session)
    )


@router.patch("/{ticket_id}", response_model=TicketRead, summary="Update a ticket")
def update_ticket(
    session: SessionDep,
    user: CurrentUser,
    ticket_id: uuid.UUID,
    payload: TicketUpdate,
) -> TicketRead:
    try:
        ticket = ticket_service.get_ticket_for_user(session, ticket_id, user)
        ticket = ticket_service.update_ticket(
            session,
            ticket,
            actor=user,
            subject=payload.subject,
            description=payload.description,
            priority=payload.priority.value if payload.priority else None,
            status=payload.status.value if payload.status else None,
            current_intent=payload.current_intent,
        )
    except ticket_service.TicketNotFoundError as exc:
        raise _not_found(exc) from exc
    except ticket_service.PermissionDeniedError as exc:
        raise _forbidden(exc) from exc
    except ticket_service.InvalidTransitionError as exc:
        raise _unprocessable(exc) from exc

    return ticket_service.serialize(ticket, policies=sla_service.get_policies(session))


@router.post("/{ticket_id}/assign", response_model=TicketRead, summary="Assign an agent")
def assign_ticket(
    session: SessionDep,
    user: CurrentUser,
    ticket_id: uuid.UUID,
    payload: AssignRequest,
) -> TicketRead:
    try:
        ticket = ticket_service.get_ticket_for_user(session, ticket_id, user)
        ticket = ticket_service.assign_ticket(
            session, ticket, agent_id=payload.agent_id, actor=user
        )
    except ticket_service.TicketNotFoundError as exc:
        raise _not_found(exc) from exc
    except ticket_service.PermissionDeniedError as exc:
        raise _forbidden(exc) from exc
    except ticket_service.ValidationError as exc:
        raise _unprocessable(exc) from exc

    return ticket_service.serialize(ticket, policies=sla_service.get_policies(session))


@router.post(
    "/{ticket_id}/feedback",
    response_model=TicketRead,
    summary="Correct the AI prediction",
)
def submit_feedback(
    session: SessionDep,
    user: CurrentUser,
    ticket_id: uuid.UUID,
    payload: FeedbackRequest,
) -> TicketRead:
    """Record a human correction of the model's intent and/or priority.

    The original prediction is preserved; the correction is appended as an event
    carrying both values, so the pair can later become a reviewed training
    example.
    """
    try:
        ticket = ticket_service.get_ticket_for_user(session, ticket_id, user)
        ticket = ticket_service.record_feedback(
            session,
            ticket,
            actor=user,
            corrected_intent=payload.corrected_intent,
            corrected_priority=(
                payload.corrected_priority.value if payload.corrected_priority else None
            ),
            reason=payload.reason,
        )
    except ticket_service.TicketNotFoundError as exc:
        raise _not_found(exc) from exc
    except ticket_service.PermissionDeniedError as exc:
        raise _forbidden(exc) from exc
    except ticket_service.ValidationError as exc:
        raise _unprocessable(exc) from exc

    return ticket_service.serialize(ticket, policies=sla_service.get_policies(session))


class CommentCreate(BaseModel):
    body: str = Field(min_length=1, max_length=5000)


@router.post(
    "/{ticket_id}/comments",
    response_model=TicketEventRead,
    status_code=status.HTTP_201_CREATED,
    summary="Add a comment",
)
def add_comment(
    session: SessionDep,
    user: CurrentUser,
    ticket_id: uuid.UUID,
    payload: CommentCreate,
) -> TicketEventRead:
    try:
        ticket = ticket_service.get_ticket_for_user(session, ticket_id, user)
        event = ticket_service.add_comment(session, ticket, actor=user, body=payload.body)
    except ticket_service.TicketNotFoundError as exc:
        raise _not_found(exc) from exc
    except ticket_service.PermissionDeniedError as exc:
        raise _forbidden(exc) from exc
    except ticket_service.ValidationError as exc:
        raise _unprocessable(exc) from exc

    return TicketEventRead.model_validate(event)


# ---------------------------------------------------------------- attachments


@router.post(
    "/{ticket_id}/attachments",
    response_model=AttachmentRead,
    status_code=status.HTTP_201_CREATED,
    summary="Attach a file to a ticket",
)
async def upload_attachment(
    session: SessionDep,
    user: CurrentUser,
    ticket_id: uuid.UUID,
    file: Annotated[UploadFile, File(description="File to attach (max 10 MB)")],
) -> AttachmentRead:
    """Store a file privately and record it against the ticket.

    The file is never served from a public path: downloads go through this API
    (which re-checks ticket access) or a short-lived signed URL.
    """
    try:
        ticket = ticket_service.get_ticket_for_user(session, ticket_id, user)
    except ticket_service.TicketNotFoundError as exc:
        raise _not_found(exc) from exc
    except ticket_service.PermissionDeniedError as exc:
        raise _forbidden(exc) from exc

    # Read one byte past the limit: enough to know it is too big without
    # buffering an arbitrarily large upload into memory first.
    data = await file.read(MAX_ATTACHMENT_BYTES + 1)
    if len(data) > MAX_ATTACHMENT_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"The file is larger than the {MAX_ATTACHMENT_BYTES // (1024 * 1024)} MB limit",
        )

    try:
        attachment = attachment_service.add_attachment(
            session,
            ticket,
            actor=user,
            filename=file.filename or "upload",
            content_type=file.content_type or "application/octet-stream",
            data=data,
        )
    except attachment_service.AttachmentForbidden as exc:
        raise _forbidden(exc) from exc
    except attachment_service.AttachmentRejected as exc:
        raise _unprocessable(exc) from exc

    return AttachmentRead.model_validate(attachment)


@router.get(
    "/{ticket_id}/attachments",
    response_model=list[AttachmentRead],
    summary="List a ticket's attachments",
)
def list_attachments(
    session: SessionDep, user: CurrentUser, ticket_id: uuid.UUID
) -> list[AttachmentRead]:
    try:
        ticket = ticket_service.get_ticket_for_user(session, ticket_id, user)
        items = attachment_service.list_attachments(session, ticket, actor=user)
    except ticket_service.TicketNotFoundError as exc:
        raise _not_found(exc) from exc
    except (ticket_service.PermissionDeniedError, attachment_service.AttachmentForbidden) as exc:
        raise _forbidden(exc) from exc

    return [AttachmentRead.model_validate(item) for item in items]


@router.get(
    "/{ticket_id}/attachments/{attachment_id}",
    summary="Download an attachment",
    response_class=Response,
)
def download_attachment(
    session: SessionDep,
    user: CurrentUser,
    ticket_id: uuid.UUID,
    attachment_id: uuid.UUID,
) -> Response:
    """Stream the file, or redirect to a short-lived signed URL.

    With S3 the API redirects so the bytes never transit the application; with
    local storage it streams them. In both cases the access check has already
    happened, which is what makes the storage private.
    """
    try:
        ticket = ticket_service.get_ticket_for_user(session, ticket_id, user)
        attachment = attachment_service.get_attachment(
            session, ticket, attachment_id, actor=user
        )
    except ticket_service.TicketNotFoundError as exc:
        raise _not_found(exc) from exc
    except (ticket_service.PermissionDeniedError, attachment_service.AttachmentForbidden) as exc:
        raise _forbidden(exc) from exc
    except attachment_service.AttachmentNotFound as exc:
        raise _not_found(exc) from exc

    storage = get_storage()
    signed = storage.signed_url(attachment.storage_key)
    if signed is not None:
        return RedirectResponse(url=signed, status_code=status.HTTP_307_TEMPORARY_REDIRECT)

    try:
        payload = storage.read(attachment.storage_key)
    except FileNotFoundError as exc:
        # The metadata row outlived the object. A real operational fault, so say
        # so rather than returning an empty 200.
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="The attachment record exists but the stored file is missing",
        ) from exc

    # Quoted and stripped: a filename is customer-supplied data going into a header.
    safe_name = attachment.filename.replace('"', "").replace("\n", "").replace("\r", "")
    return Response(
        content=payload,
        media_type=attachment.content_type,
        headers={
            "Content-Disposition": f'attachment; filename="{safe_name}"',
            "Content-Length": str(len(payload)),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


__all__ = ["router"]
