"""Authentication: login, token refresh and user provisioning."""

from __future__ import annotations

import logging

from sqlmodel import Session, select

from app.core.config import settings
from app.core.security import (
    TokenError,
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)
from app.models.base import utcnow
from app.models.enums import UserRole
from app.models.user import User
from app.schemas import TokenResponse, UserRead

logger = logging.getLogger(__name__)


class AuthenticationError(Exception):
    """Credentials are wrong, or the account cannot sign in."""


class EmailAlreadyExistsError(ValueError):
    """A user with this email already exists."""


def get_user_by_email(session: Session, email: str) -> User | None:
    return session.exec(select(User).where(User.email == email.lower())).first()


def get_user_by_id(session: Session, user_id: str) -> User | None:
    from uuid import UUID

    try:
        parsed = UUID(user_id)
    except (ValueError, AttributeError):
        return None
    return session.get(User, parsed)


def authenticate(session: Session, *, email: str, password: str) -> User:
    """Verify credentials.

    The same error is raised for "unknown email" and "wrong password" so the
    endpoint does not reveal which addresses are registered.
    """
    user = get_user_by_email(session, email)

    # Always run a verification so a missing user is not detectably faster.
    if user is None:
        verify_password(password, hash_password("placeholder-timing-equaliser"))
        raise AuthenticationError("Incorrect email or password")

    if not verify_password(password, user.password_hash):
        raise AuthenticationError("Incorrect email or password")

    if not user.is_active:
        raise AuthenticationError("This account has been deactivated")

    user.last_login_at = utcnow()
    session.add(user)
    session.commit()
    session.refresh(user)

    return user


def issue_tokens(user: User) -> TokenResponse:
    subject = str(user.id)
    return TokenResponse(
        access_token=create_access_token(subject=subject, role=user.role),
        refresh_token=create_refresh_token(subject=subject, role=user.role),
        expires_in=settings.access_token_expire_minutes * 60,
        user=UserRead.model_validate(user),
    )


def refresh(session: Session, refresh_token: str) -> TokenResponse:
    try:
        payload = decode_token(refresh_token, expected_type="refresh")
    except TokenError as exc:
        raise AuthenticationError(str(exc)) from exc

    user = get_user_by_id(session, str(payload.get("sub")))
    if user is None or not user.is_active:
        raise AuthenticationError("This account is no longer available")

    return issue_tokens(user)


def create_user(
    session: Session,
    *,
    name: str,
    email: str,
    password: str,
    role: str = UserRole.AGENT.value,
) -> User:
    normalised = email.lower()
    if get_user_by_email(session, normalised) is not None:
        raise EmailAlreadyExistsError(f"A user with email {normalised} already exists")

    user = User(
        name=name,
        email=normalised,
        role=role,
        password_hash=hash_password(password),
    )
    session.add(user)
    session.commit()
    session.refresh(user)

    logger.info("User created", extra={"user_id": str(user.id), "role": role})
    return user
