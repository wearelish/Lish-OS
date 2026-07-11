"""Repositories package — data access layer.

Repositories encapsulate all database queries, keeping SQLAlchemy
entirely out of the service and API layers.

Public API::

    from app.repositories import BaseRepository

Feature-specific repositories live alongside their domain module:

    app/repositories/health.py  — HealthRepository (connection probes)

Add new repository imports here as they are created:

    from app.repositories.employee import EmployeeRepository  # noqa: F401
"""

from app.repositories.base import BaseRepository

__all__ = ["BaseRepository"]
