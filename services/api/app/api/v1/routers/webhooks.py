"""Inbound integration endpoints."""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import ValidationError as PydanticValidationError

from app.api.deps import SessionDep
from app.core.config import settings
from app.integrations.signing import HEADER_NAME, SignatureError, verify_signature
from app.schemas import CRMWebhookPayload, WebhookAccepted
from app.services import classification_service, webhook_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


@router.post(
    "/crm",
    response_model=WebhookAccepted,
    summary="Receive a CRM ticket event",
)
async def receive_crm_webhook(request: Request, session: SessionDep) -> WebhookAccepted:
    """Accept one ticket event from the external CRM.

    Authenticated by HMAC signature rather than a bearer token, because the
    producer is a system, not a person. The signature covers the raw body, so
    this handler reads the body itself instead of letting FastAPI parse it.

    Duplicate deliveries return 200 with `duplicate: true` — the producer should
    stop retrying, and the original outcome is reported.
    """
    raw_body = await request.body()
    signature_header = request.headers.get(HEADER_NAME)

    try:
        verify_signature(
            secret=settings.webhook_hmac_secret,
            header=signature_header,
            raw_body=raw_body,
            max_skew_seconds=settings.webhook_max_skew_seconds,
        )
    except SignatureError as exc:
        logger.warning("Rejected webhook with invalid signature: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid webhook signature: {exc}",
        ) from exc

    try:
        payload = CRMWebhookPayload.model_validate_json(raw_body)
    except PydanticValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=exc.errors(),
        ) from exc

    try:
        result = webhook_service.process_crm_event(session, payload)
    except webhook_service.WebhookProcessingError as exc:
        # 500 tells a well-behaved producer to retry. The retry will reprocess
        # this event because the stored row is marked failed.
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Webhook processing failed: {exc}",
        ) from exc

    # Newly created tickets still need classifying.
    if result.ticket_id is not None and not result.duplicate:
        classification_service.enqueue_or_run(
            session, result.ticket_id, inline=settings.classify_inline
        )

    return result
