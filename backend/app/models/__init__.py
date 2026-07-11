"""Models package — SQLAlchemy ORM models and domain entities.

Public API::

    from app.models import UUIDMixin, TimestampMixin

All concrete models are imported here so that Alembic's autogenerate
can discover them via ``Base.metadata``. Add new model imports to this
file as they are created.

Example::

    from app.models.employee import Employee  # noqa: F401
"""

from app.models.base import TimestampMixin, UUIDMixin

__all__ = ["TimestampMixin", "UUIDMixin"]
