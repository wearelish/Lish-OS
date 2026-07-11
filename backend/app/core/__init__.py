"""Core package — infrastructure and cross-cutting concerns.

Sub-packages
------------
config     Application settings via environment variables.
logging    Structured logging with structlog.
database   Async SQLAlchemy engine, session factory, and ORM base.
cache      Async Redis client.
security   Hashing utilities (auth is future scope).

Backward-compatible re-exports — code that still does::

    from app.core.config import get_settings
    from app.core.database import Base, get_db
    from app.core.cache import get_redis, close_redis
    from app.core.logging import configure_logging, get_logger

...continues to work without modification.
"""

# Re-export the most commonly used symbols at package level so that
# existing imports like `from app.core.config import get_settings` still
# resolve through the sub-package __init__.py files.
from app.core.cache import close_redis, get_redis
from app.core.config import Settings, get_settings
from app.core.database import AsyncSessionLocal, Base, engine, get_db
from app.core.logging import configure_logging, get_logger
from app.core.security import constant_time_compare, generate_secret

__all__ = [
    # config
    "Settings",
    "get_settings",
    # logging
    "configure_logging",
    "get_logger",
    # database
    "AsyncSessionLocal",
    "Base",
    "engine",
    "get_db",
    # cache
    "close_redis",
    "get_redis",
    # security
    "constant_time_compare",
    "generate_secret",
]
