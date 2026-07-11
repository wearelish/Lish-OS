"""Utils package — shared, stateless helper functions.

Sub-modules
-----------
datetime    UTC-safe datetime helpers (``utcnow``, ``ensure_utc``).
pagination  ``PaginationParams`` FastAPI dependency and ``paginate()`` helper.
strings     ``slugify``, ``truncate``, and other string utilities.

Public API::

    from app.utils.datetime import utcnow, ensure_utc
    from app.utils.pagination import PaginationParams, paginate
    from app.utils.strings import slugify, truncate
"""

from app.utils.datetime import ensure_utc, utc_timestamp, utcnow
from app.utils.pagination import PaginationParams, paginate
from app.utils.strings import slugify, truncate

__all__ = [
    "ensure_utc",
    "utc_timestamp",
    "utcnow",
    "PaginationParams",
    "paginate",
    "slugify",
    "truncate",
]
