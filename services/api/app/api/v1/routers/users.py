"""User administration and the agent directory the dashboard needs."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlmodel import select

from app.api.deps import SessionDep, require_permission
from app.core.permissions import Permission
from app.core.security import hash_password
from app.models.user import User
from app.schemas import UserCreate, UserRead, UserUpdate
from app.services import auth_service

router = APIRouter(prefix="/users", tags=["users"])

ReaderUser = Annotated[User, Depends(require_permission(Permission.USERS_READ))]
AdminUser = Annotated[User, Depends(require_permission(Permission.USERS_MANAGE))]


@router.get("", response_model=list[UserRead], summary="List users")
def list_users(
    session: SessionDep,
    user: ReaderUser,
    role: Annotated[str | None, Query(max_length=20)] = None,
    active_only: Annotated[bool, Query()] = True,
) -> list[UserRead]:
    """Directory used to populate the assignment picker."""
    statement = select(User)
    if role:
        statement = statement.where(User.role == role)
    if active_only:
        statement = statement.where(User.is_active.is_(True))  # type: ignore[attr-defined]

    statement = statement.order_by(User.name.asc())  # type: ignore[attr-defined]
    return [UserRead.model_validate(row) for row in session.exec(statement).all()]


@router.post(
    "",
    response_model=UserRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a user",
)
def create_user(session: SessionDep, user: AdminUser, payload: UserCreate) -> UserRead:
    try:
        created = auth_service.create_user(
            session,
            name=payload.name,
            email=str(payload.email),
            password=payload.password,
            role=payload.role.value,
        )
    except auth_service.EmailAlreadyExistsError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc

    return UserRead.model_validate(created)


@router.patch("/{user_id}", response_model=UserRead, summary="Update a user")
def update_user(
    session: SessionDep,
    actor: AdminUser,
    user_id: uuid.UUID,
    payload: UserUpdate,
) -> UserRead:
    target = session.get(User, user_id)
    if target is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=f"User {user_id} not found"
        )

    # Guard against an admin locking themselves out of their own account.
    if target.id == actor.id and payload.is_active is False:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="You cannot deactivate your own account",
        )

    if payload.name is not None:
        target.name = payload.name
    if payload.role is not None:
        target.role = payload.role.value
    if payload.is_active is not None:
        target.is_active = payload.is_active
    if payload.password is not None:
        target.password_hash = hash_password(payload.password)

    session.add(target)
    session.commit()
    session.refresh(target)
    return UserRead.model_validate(target)
