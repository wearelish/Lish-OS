"""Core logging package.

Public API — import from here, not from sub-modules:

    from app.core.logging import configure_logging, get_logger
"""

from app.core.logging.setup import configure_logging, get_logger

__all__ = ["configure_logging", "get_logger"]
