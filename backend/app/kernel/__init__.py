"""Kernel package — application bootstrap and lifecycle management.

The kernel is responsible for wiring all layers together:
- ``application.py``  creates the configured FastAPI instance.
- ``lifespan.py``     manages startup / shutdown resource handling.

Public API::

    from app.kernel import create_app
    from app.kernel.lifespan import lifespan
"""

from app.kernel.application import create_app

__all__ = ["create_app"]
