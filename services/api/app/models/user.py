"""User accounts and roles."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, Column, String, text
from sqlmodel import Field, SQLModel

from app.models.base import timestamp_column, uuid_primary_key
from app.models.enums import UserRole


class User(SQLModel, table=True):
    __tablename__ = "users"

    id: uuid.UUID = Field(sa_column=uuid_primary_key())
    name: str = Field(sa_column=Column(String(120), nullable=False))
    email: str = Field(
        sa_column=Column(String(255), nullable=False, unique=True, index=True),
    )
    role: UserRole = Field(
        default=UserRole.AGENT,
        sa_column=Column(String(20), nullable=False, index=True),
    )
    password_hash: str = Field(sa_column=Column(String(255), nullable=False))
    is_active: bool = Field(
        default=True,
        sa_column=Column(Boolean, nullable=False, server_default=text("true")),
    )
    last_login_at: datetime | None = Field(
        default=None,
        sa_column=timestamp_column(nullable=True, default_now=False),
    )
    created_at: datetime = Field(sa_column=timestamp_column())

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"User(id={self.id}, email={self.email!r}, role={self.role})"
