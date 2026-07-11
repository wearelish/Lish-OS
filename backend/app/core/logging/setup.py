"""Structured logging configuration using structlog.

In development: pretty console output with colours.
In production:  JSON output suitable for log aggregation (Loki, CloudWatch, etc.).

Usage:
    from app.core.logging import configure_logging, get_logger

    configure_logging()            # call once at application startup
    logger = get_logger(__name__)  # get a named logger anywhere
    logger.info("hello", key="value")
"""

import logging
import sys

import structlog

from app.core.config import get_settings


def configure_logging() -> None:
    """Bootstrap structlog and the stdlib root logger.

    Must be called once before the application starts accepting requests.
    Subsequent calls are safe — structlog.configure() is idempotent.
    """
    settings = get_settings()
    log_level = getattr(logging, settings.log_level.upper(), logging.INFO)

    # Processors applied to every log record regardless of renderer
    shared_processors: list[structlog.types.Processor] = [
        structlog.contextvars.merge_contextvars,  # merge request-scoped context
        structlog.stdlib.add_logger_name,
        structlog.stdlib.add_log_level,
        structlog.stdlib.PositionalArgumentsFormatter(),
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
    ]

    # Choose renderer based on environment
    renderer: structlog.types.Processor
    if settings.is_production:
        renderer = structlog.processors.JSONRenderer()
    else:
        renderer = structlog.dev.ConsoleRenderer(colors=True)

    structlog.configure(
        processors=[
            *shared_processors,
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        wrapper_class=structlog.stdlib.BoundLogger,
        context_class=dict,
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )

    formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=shared_processors,
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            renderer,
        ],
    )

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter)

    root_logger = logging.getLogger()
    root_logger.handlers = [handler]
    root_logger.setLevel(log_level)

    # Reduce noise from verbose third-party libraries
    _quiet = ("uvicorn.access", "uvicorn.error", "sqlalchemy.engine")
    for name in _quiet:
        logging.getLogger(name).setLevel(logging.WARNING)


def get_logger(name: str) -> structlog.stdlib.BoundLogger:
    """Return a named structlog logger bound to the given module name.

    Args:
        name: Typically ``__name__`` of the calling module.

    Returns:
        A structlog BoundLogger instance.
    """
    return structlog.get_logger(name)
