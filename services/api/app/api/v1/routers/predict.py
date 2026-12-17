"""Stateless intent classification.

This is the endpoint an agent calls while reading an incoming message, before a
ticket exists. It deliberately does **not** create a ticket: classification and
ticketing are separate concerns, and an exploratory call should leave no trace
in the queue.

The uncertainty rule is enforced here in its strictest form. Below the
confidence threshold the endpoint returns `predicted_intent: null` — it declines
to give a recommendation — and carries the model's best guess separately as
`suggested_intent`, which nothing consumes automatically.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, status

from app.api.deps import CurrentUser
from app.core.permissions import Permission, has_permission
from app.schemas import PredictRequest, PredictResponse
from classifier import ModelUnavailableError, get_predictor

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/predict", tags=["classification"])


@router.post(
    "",
    response_model=PredictResponse,
    summary="Classify a message without creating a ticket",
)
def predict(user: CurrentUser, payload: PredictRequest) -> PredictResponse:
    """Predict the intent of a customer message.

    Returns `review_required: true` and a null `predicted_intent` when the model
    is below `CONFIDENCE_THRESHOLD`, so a caller cannot mistake a guess for a
    decision.
    """
    if not has_permission(user, Permission.TICKETS_CREATE):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your role is not permitted to classify messages",
        )

    try:
        predictor = get_predictor()
    except ModelUnavailableError as exc:
        # 503, not 500: the service is up, a dependency is not. The remedy is
        # operational (`make train`), so say so.
        logger.error("Classification requested but the model is unavailable: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "The intent classifier is not available on this instance. "
                "Train a model with `make train` and restart the API."
            ),
        ) from exc

    result = predictor.predict(payload.message)

    return PredictResponse(
        # The whole design in one line: an uncertain model produces no decision.
        predicted_intent=None if result.is_low_confidence else result.intent,
        suggested_intent=result.intent,
        confidence=round(float(result.confidence), 4),
        runner_up_intent=result.runner_up_intent,
        runner_up_confidence=(
            round(float(result.runner_up_confidence), 4)
            if result.runner_up_confidence is not None
            else None
        ),
        model_version=result.model_version,
        review_required=result.is_low_confidence,
        # The threshold in force on the loaded predictor, not a re-read of
        # settings: if an operator changed the env var after startup, this is
        # the number that actually decided the outcome.
        threshold=predictor.confidence_threshold,
    )
