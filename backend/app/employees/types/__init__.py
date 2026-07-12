"""Specialized AI employee type definitions for Lish OS.

Each employee class in this package is decorated with ``@employee_type``
and is automatically discovered and registered when the kernel initialises.

Available types
---------------
ceo          — CEOEmployee        — strategic direction and decision-making
developer    — DeveloperEmployee  — software development and code review
designer     — DesignerEmployee   — UX/UI design and visual communication
researcher   — ResearcherEmployee — information gathering and analysis
marketing    — MarketingEmployee  — messaging, content and campaign strategy

Import side-effects
-------------------
Importing this package registers all five types into the global
``_EMPLOYEE_REGISTRY_DISCOVERY`` set so that
``EmployeeManager.initialize()`` → ``EmployeeRegistry.discover()`` picks
them up without any explicit ``register_type()`` calls.
"""

# Import each module so its @employee_type decorators fire at import time.
from app.employees.types import (  # noqa: F401
    ceo,
    designer,
    developer,
    marketing,
    researcher,
)

__all__ = [
    "ceo",
    "designer",
    "developer",
    "marketing",
    "researcher",
]
