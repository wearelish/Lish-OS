"""Generic base repository implementing common CRUD operations.

The repository pattern isolates all database access behind a consistent
interface, keeping business logic in services free of SQLAlchemy details.

Usage::

    from app.repositories.base import BaseRepository
    from app.models.employee import Employee

    class EmployeeRepository(BaseRepository[Employee]):
        pass   # inherits create / get / list / update / delete

    # In a service or endpoint:
    repo = EmployeeRepository(db_session)
    employee = await repo.get(employee_id)
"""

from typing import Generic, TypeVar
from collections.abc import Sequence

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import Base

ModelT = TypeVar("ModelT", bound=Base)  # type: ignore[type-arg]


class BaseRepository(Generic[ModelT]):
    """Generic async repository providing standard CRUD operations.

    Type parameter ``ModelT`` must be a SQLAlchemy mapped class that
    inherits from ``app.core.database.Base``.

    Args:
        session: An open ``AsyncSession`` for the current request.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # ── Read ──────────────────────────────────────────────────────────────────

    async def get(self, model: type[ModelT], id: str) -> ModelT | None:
        """Fetch a single record by primary key.

        Args:
            model: The ORM model class to query.
            id:    Primary key value (string UUID).

        Returns:
            The model instance, or ``None`` if not found.
        """
        return await self._session.get(model, id)

    async def list(
        self,
        model: type[ModelT],
        *,
        offset: int = 0,
        limit: int = 50,
    ) -> Sequence[ModelT]:
        """Return a paginated list of records.

        Args:
            model:  The ORM model class to query.
            offset: Number of records to skip (0-indexed).
            limit:  Maximum number of records to return.

        Returns:
            A sequence of model instances.
        """
        result = await self._session.execute(
            select(model).offset(offset).limit(limit)
        )
        return result.scalars().all()

    async def count(self, model: type[ModelT]) -> int:
        """Return the total row count for a model table.

        Args:
            model: The ORM model class to count.

        Returns:
            Total number of rows.
        """
        result = await self._session.execute(
            select(func.count()).select_from(model)
        )
        return result.scalar_one()

    # ── Write ─────────────────────────────────────────────────────────────────

    async def create(self, instance: ModelT) -> ModelT:
        """Persist a new model instance.

        The instance is added to the session and flushed so that
        auto-generated columns (e.g. server-side defaults) are populated.

        Args:
            instance: An unsaved ORM model instance.

        Returns:
            The same instance, now with all database-populated fields set.
        """
        self._session.add(instance)
        await self._session.flush()
        await self._session.refresh(instance)
        return instance

    async def update(self, instance: ModelT) -> ModelT:
        """Persist changes to an existing model instance.

        Merges and flushes the instance so updated fields are written.

        Args:
            instance: A dirty (modified) ORM model instance.

        Returns:
            The refreshed instance.
        """
        merged = await self._session.merge(instance)
        await self._session.flush()
        await self._session.refresh(merged)
        return merged

    async def delete(self, instance: ModelT) -> None:
        """Delete a model instance from the database.

        Args:
            instance: The ORM model instance to delete.
        """
        await self._session.delete(instance)
        await self._session.flush()
