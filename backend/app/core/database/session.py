"""Async SQLAlchemy engine, session factory, and base ORM class.

Architecture:
    - ``engine``            — single shared async engine for the process.
    - ``AsyncSessionLocal`` — session factory; produces one session per request.
    - ``Base``              — declarative base; all ORM models inherit from this.
    - ``get_db``            — FastAPI dependency that yields a session with
                              automatic commit on success and rollback on error.
"""

from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.core.config import get_settings

settings = get_settings()

# ── Engine ────────────────────────────────────────────────────────────────────
engine = create_async_engine(
    settings.database_url,
    # Echo SQL only in non-production environments (helpful for debugging)
    echo=not settings.is_production,
    # Pre-ping tests a connection before using it, recovering from idle timeouts
    pool_pre_ping=True,
    pool_size=10,
    max_overflow=20,
)

# ── Session factory ───────────────────────────────────────────────────────────
AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    # Don't expire attributes after commit — avoids lazy-load errors in async
    expire_on_commit=False,
)


# ── ORM base ──────────────────────────────────────────────────────────────────
class Base(DeclarativeBase):
    """Declarative base class for all SQLAlchemy ORM models.

    Import this in model files and inherit from it:

        from app.core.database import Base

        class MyModel(Base):
            __tablename__ = "my_table"
            ...
    """


# ── FastAPI dependency ────────────────────────────────────────────────────────
async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """Yield an async database session for use as a FastAPI dependency.

    Commits on successful completion, rolls back on any exception, and
    always closes the session when the request is finished.

    Usage:
        @router.get("/items")
        async def list_items(db: Annotated[AsyncSession, Depends(get_db)]):
            ...
    """
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
