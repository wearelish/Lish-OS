"""In-process event bus (stub).

Provides a minimal synchronous event bus for decoupling components.
Replace or extend with a distributed broker (Redis Streams, RabbitMQ,
Kafka) in a future sprint when cross-service messaging is needed.

Usage::

    from app.events.bus import EventBus

    bus = EventBus()

    @bus.on("employee.created")
    async def notify(payload: dict) -> None:
        ...

    await bus.emit("employee.created", {"id": "..."})
"""

from collections import defaultdict
from collections.abc import Callable, Coroutine
from typing import Any

from app.core.logging import get_logger

logger = get_logger(__name__)

# Type alias for an async event handler
Handler = Callable[[dict[str, Any]], Coroutine[Any, Any, None]]


class EventBus:
    """Lightweight in-process async event bus.

    Handlers are registered per event name and invoked sequentially
    when the event is emitted.  Errors in one handler do not prevent
    subsequent handlers from running.
    """

    def __init__(self) -> None:
        self._handlers: dict[str, list[Handler]] = defaultdict(list)

    def on(self, event: str) -> Callable[[Handler], Handler]:
        """Decorator to register a handler for a named event.

        Args:
            event: The event name string (e.g. ``"employee.created"``).

        Returns:
            A decorator that registers and returns the handler unchanged.
        """

        def decorator(handler: Handler) -> Handler:
            self._handlers[event].append(handler)
            logger.debug(
                "event handler registered", event=event, handler=handler.__name__
            )
            return handler

        return decorator

    async def emit(self, event: str, payload: dict[str, Any] | None = None) -> None:
        """Emit an event and invoke all registered handlers.

        Args:
            event:   The event name string.
            payload: Optional dictionary of event data.
        """
        payload = payload or {}
        handlers = self._handlers.get(event, [])
        logger.debug("event emitted", event=event, handler_count=len(handlers))
        for handler in handlers:
            try:
                await handler(payload)
            except Exception as exc:
                logger.error(
                    "event handler error",
                    event=event,
                    handler=handler.__name__,
                    error=str(exc),
                )


# Module-level singleton bus; import and use directly in services
bus = EventBus()
