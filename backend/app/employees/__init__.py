"""Employees package — AI digital employee framework.

Sub-modules
-----------
base_employee.py     BaseEmployee ABC + EmployeeConfig / TaskContext / TaskResult.
employee_registry.py EmployeeRegistry — type + instance registry + discovery.
employee_manager.py  EmployeeManager  — application-level lifecycle manager.
task.py              TaskStatus, TaskPriority, EmployeeTask, ExecutionPlan.
planner.py           TaskPlanner — rule-based goal decomposition.
dispatcher.py        TaskDispatcher, DispatchResult, DispatchSummary,
                     DispatchStatus, DispatchError.
executor.py          TaskExecutor, ExecutionResult, ExecutionSummary,
                     ExecutionStatus, ExecutionError.
types/               Specialized employee type implementations.
base.py              Sprint 2 stub (preserved for compat).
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
from app.employees.dispatcher import (
    DispatchError,
    DispatchResult,
    DispatchStatus,
    DispatchSummary,
    TaskDispatcher,
)
from app.employees.employee_manager import EmployeeManager
from app.employees.employee_registry import EmployeeRegistry
from app.employees.executor import (
    ExecutionError,
    ExecutionResult,
    ExecutionStatus,
    ExecutionSummary,
    TaskExecutor,
)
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
    # Dispatch
    "DispatchError",
    "DispatchResult",
    "DispatchStatus",
    "DispatchSummary",
    "TaskDispatcher",
    # Execution
    "ExecutionError",
    "ExecutionResult",
    "ExecutionStatus",
    "ExecutionSummary",
    "TaskExecutor",
]
