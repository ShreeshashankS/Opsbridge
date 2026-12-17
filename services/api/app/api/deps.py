"""FastAPI dependencies: database session, current user, permission gates."""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlmodel import Session

from app.core.permissions import Permission, has_permission
from app.core.security import TokenError, decode_token
from app.db import get_session
from app.models.user import User
from app.services import auth_service

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login", auto_error=False)

SessionDep = Annotated[Session, Depends(get_session)]


def _unauthorised(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_user(
    session: SessionDep,
    token: Annotated[str | None, Depends(oauth2_scheme)] = None,
) -> User:
    if not token:
        raise _unauthorised("Not authenticated")

    try:
        payload = decode_token(token, expected_type="access")
    except TokenError as exc:
        raise _unauthorised(str(exc)) from exc

    user = auth_service.get_user_by_id(session, str(payload.get("sub")))
    if user is None:
        raise _unauthorised("User no longer exists")
    if not user.is_active:
        raise _unauthorised("This account has been deactivated")

    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_permission(permission: Permission) -> Callable[..., User]:
    """Build a dependency that enforces one permission.

    Usage:  user: Annotated[User, Depends(require_permission(Permission.ANALYTICS_READ))]
    """

    def dependency(user: CurrentUser) -> User:
        if not has_permission(user, permission):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    f"Your role ('{user.role}') is not permitted to perform this action "
                    f"({permission.value})"
                ),
            )
        return user

    return dependency
