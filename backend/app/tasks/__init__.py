"""Tasks package — background job management.

Provides a simple in-process task registry as a placeholder until a
production task queue (ARQ, Celery, Dramatiq) is integrated.

Public API::

    from app.tasks import task_registry

    @task_registry.register("my_task")
    async def my_task(payload: dict) -> None: ...

    await task_registry.run("my_task", {"key": "value"})
"""

from app.tasks.registry import TaskRegistry, task_registry

__all__ = ["TaskRegistry", "task_registry"]
