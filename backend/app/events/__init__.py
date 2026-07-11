"""Events package — event-driven architecture support.

Provides a lightweight in-process event bus for decoupling components
within the same process.  Future sprints may replace this with a
distributed message broker (Redis Streams, RabbitMQ, etc.).

Public API::

    from app.events import bus
    from app.events.bus import EventBus

    @bus.on("some.event")
    async def handler(payload: dict) -> None: ...

    await bus.emit("some.event", {"key": "value"})
"""

from app.events.bus import EventBus, bus

__all__ = ["EventBus", "bus"]
