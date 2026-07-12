"""Employees package — AI digital employee framework.

Sub-modules
-----------
base_employee.py     BaseEmployee ABC + EmployeeConfig / TaskContext / TaskResult
                     + EmployeeCapability + EmployeeMetadata + @employee_type decorator.
employee_registry.py EmployeeRegistry — type registry + instance registry + discovery.
employee_manager.py  EmployeeManager  — application-level lifecycle manager.
task.py              TaskStatus, TaskPriority, EmployeeTask, ExecutionPlan.
planner.py           TaskPlanner — rule-based goal decomposition.
types/               Specialized employee type implementations:
                       ceo, developer, designer, researcher, marketing.
base.py              Sprint 2 BaseEmployee stub (preserved for compat).

Public API::

    from app.employees import (
        BaseEmployee, EmployeeConfig, EmployeeCapability, EmployeeMetadata,
        TaskContext, TaskResult, EmployeeRegistry, EmployeeManager, EmployeeState,
        employee_type,
        TaskStatus, TaskPriority, EmployeeTask, ExecutionPlan,
        TaskPlanner,
    )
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
from app.employees.planner import TaskPlanner
from app.employees.task import (
    EmployeeTask,
    ExecutionPlan,
    TaskPriority,
    TaskStatus,
)

__all__ = [
    # Base framework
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
    # Task planning
    "EmployeeTask",
    "ExecutionPlan",
    "TaskPlanner",
    "TaskPriority",
    "TaskStatus",
]
