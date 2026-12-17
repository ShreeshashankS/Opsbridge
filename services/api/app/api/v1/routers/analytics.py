"""Analytics endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import SessionDep, require_permission
from app.core.permissions import Permission
from app.models.user import User
from app.schemas import SlaResponse, SummaryResponse
from app.services import analytics_service

router = APIRouter(prefix="/analytics", tags=["analytics"])

AnalyticsUser = Annotated[User, Depends(require_permission(Permission.ANALYTICS_READ))]


@router.get("/summary", response_model=SummaryResponse, summary="Dashboard summary")
def summary(session: SessionDep, user: AnalyticsUser) -> SummaryResponse:
    """Ticket counts, the AI review backlog, resolution time and override rate."""
    return analytics_service.summary(session)


@router.get("/sla", response_model=SlaResponse, summary="SLA performance")
def sla(session: SessionDep, user: AnalyticsUser) -> SlaResponse:
    """Breach and at-risk counts, plus compliance broken down by priority."""
    return analytics_service.sla_report(session)
