"""Employees package — AI digital employee definitions and lifecycle (future).

Sprint 2 defines the interface only.  No employees are implemented yet.
Concrete employee types and their database models will be introduced in
a future sprint.

Public API::

    from app.employees import BaseEmployee, EmployeeConfig

    class ResearcherEmployee(BaseEmployee):
        async def execute(self, instruction: str, **ctx) -> str:
            ...
"""

from app.employees.base import BaseEmployee, EmployeeConfig

__all__ = ["BaseEmployee", "EmployeeConfig"]
