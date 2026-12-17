"""Shared column constructors.

Keeping these in one place makes the schema conventions obvious: UUID primary
keys, timezone-aware timestamps, and JSONB payloads everywhere.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Column, DateTime, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID


def utcnow() -> datetime:
    """Timezone-aware UTC now.

    Everything in this application is stored in UTC; the UI formats for display.
    """
    return datetime.now(UTC)


def uuid_primary_key() -> Any:
    """A UUID primary key, generated client-side so the id exists before the flush."""
    return Column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


def timestamp_column(*, nullable: bool = False, default_now: bool = True) -> Any:
    """A timezone-aware timestamp column.

    `default_now` sets a server-side default (declared in DDL) as well as a
    Python-side default, so rows inserted by raw SQL are still stamped.
    """
    kwargs: dict[str, Any] = {"nullable": nullable}
    if default_now:
        kwargs["server_default"] = func.now()
    return Column(DateTime(timezone=True), **kwargs)


def jsonb_column(*, nullable: bool = False, default: Any = None) -> Any:
    """A JSONB column.

    `default` is applied by the database, which keeps value semantics clean
    (`{}` rather than a shared mutable Python default).
    """
    kwargs: dict[str, Any] = {"nullable": nullable}
    if default is not None:
        kwargs["default"] = default
    return Column(JSONB(astext_type=None), **kwargs)


def utc_datetime(value: datetime) -> datetime:
    """Normalise a datetime to aware UTC. Naive datetimes are assumed to be UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)
