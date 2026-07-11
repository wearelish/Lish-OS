"""Core configuration package.

Public API — import from here, not from sub-modules:

    from app.core.config import Settings, get_settings
"""

from app.core.config.settings import Settings, get_settings

__all__ = ["Settings", "get_settings"]
