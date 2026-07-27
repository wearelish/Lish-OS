"""Engineering package — Autonomous Software Engineering Engine (Sprint 17).

Public API::

    from app.engineering import (
        EngineeringManager,
        EngineeringSession,
        EngineeringStatus,
        GoalInterpreter,
        GoalCategory,
        ComplexityLevel,
        ExecutionSupervisor,
        ValidationEngine,
        EngineeringReporter,
    )
"""

from app.engineering.engineering_manager import EngineeringManager
from app.engineering.engineering_reporter import (
    EngineeringReport,
    EngineeringReporter,
)
from app.engineering.engineering_session import (
    EngineeringSession,
    EngineeringStage,
    EngineeringStatus,
    StageRecord,
)
from app.engineering.execution_supervisor import (
    ExecutionSupervisor,
    SupervisorState,
    WorkerProgress,
)
from app.engineering.goal_interpreter import (
    ComplexityLevel,
    GoalCategory,
    GoalInterpretation,
    GoalInterpreter,
)
from app.engineering.validation_engine import (
    ValidationCheck,
    ValidationEngine,
    ValidationResult,
    ValidationSeverity,
)

__all__ = [
    # Goal interpretation
    "GoalInterpreter",
    "GoalCategory",
    "ComplexityLevel",
    "GoalInterpretation",
    # Session
    "EngineeringSession",
    "EngineeringStatus",
    "EngineeringStage",
    "StageRecord",
    # Supervisor
    "ExecutionSupervisor",
    "WorkerProgress",
    "SupervisorState",
    # Validation
    "ValidationEngine",
    "ValidationResult",
    "ValidationCheck",
    "ValidationSeverity",
    # Reporter
    "EngineeringReporter",
    "EngineeringReport",
    # Manager
    "EngineeringManager",
]
