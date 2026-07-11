"""Services package — business logic layer.

Services sit between the API layer (routers) and the data layer
(repositories).  They contain all domain rules and orchestration logic.

Public API::

    from app.services import BaseService
    from app.services.health import HealthService

Add new service imports here as they are created:

    from app.services.employee import EmployeeService  # noqa: F401
"""

from app.services.base import BaseService
from app.services.health import HealthService

__all__ = ["BaseService", "HealthService"]
