"""Base service class.

Services contain business logic and orchestrate repositories.
They must never import directly from FastAPI (no Request, Depends, etc.)
and must never write raw SQL.

Usage::

    from app.services.base import BaseService

    class EmployeeService(BaseService):
        def __init__(self, repo: EmployeeRepository) -> None:
            super().__init__()
            self._repo = repo
"""

from app.core.logging import get_logger


class BaseService:
    """Root service providing a pre-configured logger.

    All application services should inherit from this class so they
    receive a consistent, named logger without boilerplate.
    """

    def __init__(self) -> None:
        # Logger name is the fully-qualified class name, e.g.
        # "app.services.health.HealthService"
        self._logger = get_logger(
            f"{self.__class__.__module__}.{self.__class__.__name__}"
        )
