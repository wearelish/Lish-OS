"""Lish OS — application entry point.

This module is intentionally minimal.  All application construction
logic lives in ``app.kernel.application.create_app()``.

Uvicorn is pointed at ``app.main:app``:

    uvicorn app.main:app --host 0.0.0.0 --port 8000

The ``configure_logging()`` call must happen before ``create_app()``
so that structlog is set up before FastAPI or any imported module
emits its first log record.
"""

from app.core.logging import configure_logging
from app.kernel import create_app

# Bootstrap structured logging before anything else imports logging
configure_logging()

# Build and export the ASGI application.
# Uvicorn, Gunicorn, and tests all import ``app`` from this module.
app = create_app()
