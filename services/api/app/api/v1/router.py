"""API v1 route table."""

from fastapi import APIRouter

from app.api.v1.routers import analytics, auth, predict, tickets, users, webhooks

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(auth.router)
api_router.include_router(predict.router)
api_router.include_router(tickets.router)
api_router.include_router(analytics.router)
api_router.include_router(users.router)
api_router.include_router(webhooks.router)

__all__ = ["api_router"]
