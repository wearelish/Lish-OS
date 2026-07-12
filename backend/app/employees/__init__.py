"""Employees package — AI digital employee framework.

Sub-modules
-----------
base_employee.py     BaseEmployee ABC + EmployeeConfig / TaskContext / TaskResult
                     + EmployeeCapability + EmployeeMetadata + @employee_type decorator.
employee_registry.py EmployeeRegistry — type registry + instance registry + discovery.
employee_manager.py  EmployeeManager  — application-level lifecycle manager.
types/               Specialized employee type implementations:
                       ceo, developer, designer, researcher, marketing.
base.py              Sprint 2 BaseEmployee stub (preserved for compat).

Public API::

    from app.employees import (
        BaseEmployee, EmployeeConfig, EmployeeCapability, EmployeeMetadata,
        TaskContext, TaskResult, EmployeeRegistry, EmployeeManager, EmployeeState,
        employee_type,
    )

    # Specialized types (also auto-discovered at kernel init):
    from app.employees.types.ceo import CEOEmployee
    from app.employees.types.developer import DeveloperEmployee
    from app.employees.types.designer import DesignerEmployee
    from app.employees.types.researcher import ResearcherEmployee
    from app.employees.types.marketing import MarketingEmployee
"""

from app.employees.base_employee import (
    BaseEmployee,
    EmployeeCapability,
    EmployeeConfig,
    EmployeeMetadata,
    EmployeeState,
    TaskContext,
    TaskResult,
    employee_type,
)
from app.employees.employee_manager import EmployeeManager
from app.employees.employee_registry import EmployeeRegistry

__all__ = [
    "BaseEmployee",
    "EmployeeCapability",
    "EmployeeConfig",
    "EmployeeManager",
    "EmployeeMetadata",
    "EmployeeRegistry",
    "EmployeeState",
    "TaskContext",
    "TaskResult",
    "employee_type",
]
