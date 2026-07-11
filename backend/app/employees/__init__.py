"""Employees package — AI digital employee framework.

Sub-modules
-----------
base_employee.py     BaseEmployee ABC + EmployeeConfig / TaskContext / TaskResult.
employee_registry.py EmployeeRegistry — maps type names to classes.
base.py              Sprint 2 BaseEmployee stub (preserved for compat).

Public API::

    from app.employees import (
        BaseEmployee, EmployeeConfig, TaskContext, TaskResult,
        EmployeeRegistry, EmployeeState,
    )
"""

from app.employees.base_employee import (
    BaseEmployee,
    EmployeeConfig,
    EmployeeState,
    TaskContext,
    TaskResult,
)
from app.employees.employee_registry import EmployeeRegistry

__all__ = [
    "BaseEmployee",
    "EmployeeConfig",
    "EmployeeState",
    "TaskContext",
    "TaskResult",
    "EmployeeRegistry",
]
