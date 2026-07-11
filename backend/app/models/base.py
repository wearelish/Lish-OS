"""Base ORM model with common columns shared across all entities.

Every concrete model should inherit from ``TimestampMixin`` (or both mixins)
to get audit columns for free, and from ``app.core.database.Base`` for the
SQLAlchemy declarative machinery.

Example::

    from app.core.database import Base
    from app.models.base import UUIDMixin, TimestampMixin

    class MyModel(UUIDMixin, TimestampMixin, Base):
        __tablename__ = "my_table"
        name: Mapped[str] = mapped_column(String(255))
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import DateTime, String
from sqlalchemy.orm import Mapped, mapped_column


def _utcnow() -> datetime:
    """Return the current UTC time as a timezone-aware datetime."""
    return datetime.now(timezone.utc)


class UUIDMixin:
    """Adds a UUID primary key column named ``id``.

    Uses Python-side UUID generation so the value is available
    immediately after object construction, before the INSERT flush.
    """

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
        doc="Universally unique identifier for this record.",
    )


class TimestampMixin:
    """Adds ``created_at`` and ``updated_at`` audit timestamp columns.

    Both columns are set automatically — ``created_at`` on INSERT,
    ``updated_at`` on every INSERT and UPDATE via the ``onupdate`` hook.
    """

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=_utcnow,
        nullable=False,
        doc="UTC timestamp when this record was first created.",
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=_utcnow,
        onupdate=_utcnow,
        nullable=False,
        doc="UTC timestamp when this record was last modified.",
    )
