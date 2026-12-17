"""Authentication endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm

from app.api.deps import CurrentUser, SessionDep
from app.schemas import (
    LoginRequest,
    RefreshRequest,
    RegisterRequest,
    TokenResponse,
    UserRead,
)
from app.services import auth_service

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post(
    "/register",
    response_model=UserRead,
    status_code=status.HTTP_201_CREATED,
    summary="Self-register as an agent",
)
def register(session: SessionDep, payload: RegisterRequest) -> UserRead:
    """Create an agent account.

    The role is fixed to `agent`: it is not accepted from the request body, so
    registration cannot be used to mint a supervisor or admin. Elevated accounts
    are created by an admin through `POST /users`.
    """
    try:
        user = auth_service.create_user(
            session,
            name=payload.name,
            email=str(payload.email),
            password=payload.password,
            role="agent",
        )
    except auth_service.EmailAlreadyExistsError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc

    return UserRead.model_validate(user)


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Log in with the OAuth2 password form",
)
def login(
    session: SessionDep,
    form: Annotated[OAuth2PasswordRequestForm, Depends()],
) -> TokenResponse:
    """OAuth2-compatible login.

    The `username` field carries the email address; that is the convention the
    OAuth2 password flow uses and it is what the Swagger "Authorize" button sends.
    """
    try:
        user = auth_service.authenticate(
            session, email=form.username, password=form.password
        )
    except auth_service.AuthenticationError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    return auth_service.issue_tokens(user)


@router.post(
    "/login/json",
    response_model=TokenResponse,
    summary="Log in with a JSON body",
)
def login_json(session: SessionDep, payload: LoginRequest) -> TokenResponse:
    """JSON login, for the web client.

    The OAuth2 form endpoint exists for OpenAPI tooling and curl; browsers are
    happier posting JSON.
    """
    try:
        user = auth_service.authenticate(
            session, email=payload.email, password=payload.password
        )
    except auth_service.AuthenticationError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    return auth_service.issue_tokens(user)


@router.post("/refresh", response_model=TokenResponse, summary="Exchange a refresh token")
def refresh_token(session: SessionDep, payload: RefreshRequest) -> TokenResponse:
    try:
        return auth_service.refresh(session, payload.refresh_token)
    except auth_service.AuthenticationError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


@router.get("/me", response_model=UserRead, summary="The authenticated user")
def read_me(user: CurrentUser) -> UserRead:
    return UserRead.model_validate(user)
