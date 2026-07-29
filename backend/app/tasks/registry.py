"""Background task registry (stub).

Provides a simple registry for named background tasks that can be
enqueued and executed asynchronously.  This is a local in-process
implementation intended as a placeholder until a proper task queue
(Celery, ARQ, Dramatiq) is introduced in a future sprint.

Usage::

    from app.tasks.registry import task_registry

    @task_registry.register("send_email")
    async def send_email(payload: dict) -> None:
        ...

    await task_registry.run("send_email", {"to": "user@example.com"})
"""

from collections.abc import Callable, Coroutine
from typing import Any

from app.core.logging import get_logger

logger = get_logger(__name__)

TaskFn = Callable[[dict[str, Any]], Coroutine[Any, Any, None]]


class TaskRegistry:
    """Registry that maps task names to async callables.

    In-process only — no persistence, no retries, no distributed workers.
    Swap the internals for a real queue backend without changing call sites.
    """

    def __init__(self) -> None:
        self._tasks: dict[str, TaskFn] = {}

    def register(self, name: str) -> Callable[[TaskFn], TaskFn]:
        """Decorator to register a named async task.

        Args:
            name: Unique task identifier string.

        Returns:
            A decorator that registers and returns the task function.
        """

        def decorator(fn: TaskFn) -> TaskFn:
            self._tasks[name] = fn
            logger.debug("task registered", task=name)
            return fn

        return decorator

    async def run(self, name: str, payload: dict[str, Any] | None = None) -> None:
        """Execute a registered task by name.

        Args:
            name:    The task name as registered.
            payload: Optional data dictionary passed to the task function.

        Raises:
            KeyError: If no task with ``name`` is registered.
        """
        if name not in self._tasks:
            raise KeyError(f"No task registered with name '{name}'")
        payload = payload or {}
        logger.info("running task", task=name)
        await self._tasks[name](payload)

    def list_tasks(self) -> list[str]:
        """Return the names of all registered tasks."""
        return list(self._tasks.keys())


# Module-level singleton registry
task_registry = TaskRegistry()
