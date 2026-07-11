"""Date and time utilities.

All datetimes in Lish OS are UTC. This module provides helpers that
enforce that convention and avoid scattered ``datetime.utcnow()`` calls
(which return naive datetimes and are deprecated in Python 3.12+).
"""

from datetime import datetime, timezone


def utcnow() -> datetime:
    """Return the current UTC time as a timezone-aware datetime.

    Prefer this over ``datetime.utcnow()`` which returns a naive datetime
    and is deprecated in Python 3.12+.

    Returns:
        Timezone-aware ``datetime`` in UTC.
    """
    return datetime.now(timezone.utc)


def utc_timestamp() -> float:
    """Return the current UTC time as a UNIX timestamp (float seconds).

    Returns:
        Seconds since the UNIX epoch as a float.
    """
    return datetime.now(timezone.utc).timestamp()


def ensure_utc(dt: datetime) -> datetime:
    """Ensure a datetime is timezone-aware and in UTC.

    - If the datetime is already UTC-aware, it is returned unchanged.
    - If it is naive, it is assumed to be UTC and made aware.
    - If it has a non-UTC timezone, it is converted to UTC.

    Args:
        dt: Any ``datetime`` object.

    Returns:
        A timezone-aware UTC ``datetime``.
    """
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)
