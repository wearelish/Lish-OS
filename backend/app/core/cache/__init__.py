"""Core cache package.

Public API — import from here, not from sub-modules:

    from app.core.cache import get_redis, close_redis
"""

from app.core.cache.client import close_redis, get_redis

__all__ = ["close_redis", "get_redis"]
