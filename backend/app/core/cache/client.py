"""Async Redis client lifecycle management.

Provides a lazily-initialised singleton Redis client and a FastAPI
dependency for injecting it into route handlers.

Usage:
    # As a FastAPI dependency:
    async def my_endpoint(redis: Annotated[Redis, Depends(get_redis)]):
        await redis.set("key", "value", ex=60)

    # Direct access (e.g. from services):
    from app.core.cache import get_redis
    redis = await get_redis()
"""

from redis.asyncio import Redis, from_url

from app.core.config import get_settings

# Module-level singleton; initialised on first call to get_redis()
_redis_client: Redis | None = None


async def get_redis() -> Redis:
    """Return the shared Redis client, creating it on first call.

    The client is reused for the lifetime of the process.  The connection
    pool is managed internally by redis-py.

    Returns:
        An async Redis client with UTF-8 decoded responses.
    """
    global _redis_client
    if _redis_client is None:
        settings = get_settings()
        _redis_client = from_url(
            settings.redis_url,
            encoding="utf-8",
            decode_responses=True,
        )
    return _redis_client


async def close_redis() -> None:
    """Close the Redis connection pool gracefully.

    Should be called during application shutdown to release connections
    cleanly before the process exits.
    """
    global _redis_client
    if _redis_client is not None:
        await _redis_client.aclose()
        _redis_client = None
