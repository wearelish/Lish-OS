"""Core security package.

Authentication and authorization are NOT implemented in Sprint 2.
This package provides foundational utilities (token generation, hashing)
that future sprints will build on.

Public API:

    from app.core.security import generate_secret, constant_time_compare
"""

from app.core.security.hashing import constant_time_compare, generate_secret

__all__ = ["constant_time_compare", "generate_secret"]
