"""WorkflowExecutor — executes a WorkflowPlan through ToolManager.

Never calls tools directly.  Every tool invocation is delegated to
:meth:`ToolManager.execute_tool` so permissions, logging, and timing
remain centralised.

Execution model
---------------
Steps execute sequentially in plan order.  The executor honours the
dependency graph: a step runs only when all its declared dependency IDs
have reached COMPLETED status.  Steps with no dependencies (or whose
dependencies are all done) are eligible to run immediately.

Parallel execution within a wave is represented in the plan but is
currently executed sequentially — this keeps the executor simple while
preserving the parallel structure for future async upgrades.

Retry behaviour
---------------
When a step fails and its :class:`RetryPolicy` permits retries, the
executor waits ``retry_delay_s`` seconds and tries again.  On final
failure the step is marked FAILED.

If a dependency step is FAILED or SKIPPED and the dependent step has
``skip_on_dep_failure=True``, the dependent step is SKIPPED with a
descriptive reason.  Otherwise it is marked FAILED.

Classes
-------
WorkflowResult    — aggregate outcome of a full WorkflowPlan execution.
WorkflowExecutor  — executes WorkflowPlan via ToolManager.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from app.core.logging import get_logger
from app.workflows.workflow_plan import WorkflowPlan
from app.workflows.workflow_step import StepStatus, WorkflowStep

if TYPE_CHECKING:
    from app.tools.tool_manager import ToolManager

logger = get_logger(__name__)


# ── WorkflowResult ────────────────────────────────────────────────────────────


@dataclass
class WorkflowResult:
    """Aggregate outcome of a full :class:`WorkflowPlan` execution.

    Attributes:
        plan_id:          ID of the executed plan.
        task:             The original task description.
        is_successful:    ``True`` when every step completed without failure.
        total_steps:      Total number of steps in the plan.
        completed_steps:  Steps that reached COMPLETED status.
        failed_steps:     Steps that reached FAILED status.
        skipped_steps:    Steps that were SKIPPED.
        total_duration_ms: Wall-clock time for the entire execution.
        steps:            Ordered list of executed steps (with runtime state).
        tool_usage:       ``{tool_name: invocation_count}`` summary.
        error_summary:    Human-readable failure summary, or ``None``.
        metadata:         Arbitrary extra metadata.
        executed_at:      UTC timestamp when execution finished.
    """

    plan_id: str
    task: str
    is_successful: bool
    total_steps: int
    completed_steps: int
    failed_steps: int
    skipped_steps: int
    total_duration_ms: float
    steps: list[WorkflowStep]
    tool_usage: dict[str, int]
    error_summary: str | None
    metadata: dict[str, Any] = field(default_factory=dict)
    executed_at: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation."""
        return {
            "plan_id": self.plan_id,
            "task": self.task,
            "is_successful": self.is_successful,
            "total_steps": self.total_steps,
            "completed_steps": self.completed_steps,
            "failed_steps": self.failed_steps,
            "skipped_steps": self.skipped_steps,
            "total_duration_ms": self.total_duration_ms,
            "tool_usage": self.tool_usage,
            "error_summary": self.error_summary,
            "metadata": self.metadata,
            "executed_at": self.executed_at.isoformat(),
            "steps": [s.to_dict() for s in self.steps],
        }

    def __repr__(self) -> str:
        return (
            f"<WorkflowResult plan={self.plan_id[:8]!r} "
            f"steps={self.total_steps} "
            f"ok={self.completed_steps} "
            f"failed={self.failed_steps}>"
        )


# ── WorkflowExecutor ──────────────────────────────────────────────────────────


class WorkflowExecutor:
    """Executes a :class:`WorkflowPlan` step-by-step through ToolManager.

    Args:
        tool_manager: The :class:`ToolManager` to delegate all tool
                      invocations to.  May be ``None`` before the Kernel
                      is initialised; all steps will fail with a
                      descriptive error.
        employee_type: Optional employee type forwarded to
                       :meth:`ToolManager.execute_tool` for permission checks.
    """

    def __init__(
        self,
        tool_manager: "ToolManager | None" = None,
        employee_type: str | None = None,
    ) -> None:
        self._manager = tool_manager
        self._employee_type = employee_type
        self._total_executed: int = 0
        self._total_succeeded: int = 0
        self._total_failed: int = 0

    # ── Dependency injection ──────────────────────────────────────────────────

    def set_tool_manager(self, manager: "ToolManager") -> None:
        """Inject or replace the ToolManager.

        Args:
            manager: A fully initialised :class:`ToolManager`.
        """
        self._manager = manager

    # ── Public API ────────────────────────────────────────────────────────────

    async def execute(
        self,
        plan: WorkflowPlan,
        *,
        employee_type: str | None = None,
        context: dict[str, Any] | None = None,
    ) -> WorkflowResult:
        """Execute all steps in *plan* in dependency order.

        Args:
            plan:          The :class:`WorkflowPlan` to execute.
            employee_type: Override the instance-level employee type for
                           this particular execution.
            context:       Optional workflow-level context dict.  Step
                           ``condition`` keys are looked up here.

        Returns:
            A :class:`WorkflowResult` with full per-step detail.
        """
        etype = employee_type or self._employee_type
        context = context or {}
        t0 = time.monotonic()

        logger.info(
            "workflow_executor: started",
            plan_id=plan.plan_id,
            task=plan.task[:80],
            steps=plan.total_steps,
            employee_type=etype,
        )

        completed_ids: set[str] = set()
        failed_ids: set[str] = set()

        for step in plan.steps:
            await self._execute_step(
                step, plan, completed_ids, failed_ids, etype, context
            )

        total_ms = (time.monotonic() - t0) * 1000
        result = self._build_result(plan, total_ms)

        logger.info(
            "workflow_executor: completed",
            plan_id=plan.plan_id,
            is_successful=result.is_successful,
            completed=result.completed_steps,
            failed=result.failed_steps,
            skipped=result.skipped_steps,
            duration_ms=round(total_ms, 1),
        )
        return result

    # ── Private helpers ───────────────────────────────────────────────────────

    async def _execute_step(
        self,
        step: WorkflowStep,
        plan: WorkflowPlan,
        completed_ids: set[str],
        failed_ids: set[str],
        employee_type: str | None,
        context: dict[str, Any],
    ) -> None:
        """Execute a single step, honouring deps, conditions, and retries.

        Mutates *step* in place and updates *completed_ids* / *failed_ids*.
        """
        # ── Dependency check ──────────────────────────────────────────────────
        for dep_id in step.dependencies:
            if dep_id in failed_ids:
                # A dependency failed
                dep_step = plan.get_step(dep_id)
                dep_name = dep_step.tool_name if dep_step else dep_id[:8]
                if step.skip_on_dep_failure:
                    step.mark_skipped(
                        f"Dependency '{dep_name}' ({dep_id[:8]}) failed; step skipped."
                    )
                else:
                    step.mark_failed(
                        f"Dependency '{dep_name}' ({dep_id[:8]}) failed.",
                        duration_ms=0.0,
                    )
                    failed_ids.add(step.step_id)
                logger.info(
                    "workflow_executor: step dep-failed",
                    step_id=step.step_id[:8],
                    tool=step.tool_name,
                    status=step.status.name,
                    dep=dep_id[:8],
                )
                return

            if dep_id not in completed_ids:
                # Dependency not yet complete (shouldn't happen in sequential
                # execution but guard defensively)
                step.mark_failed(
                    f"Dependency '{dep_id[:8]}' has not completed.",
                    duration_ms=0.0,
                )
                failed_ids.add(step.step_id)
                return

        # ── Condition check ───────────────────────────────────────────────────
        if step.condition is not None:
            if not context.get(step.condition):
                step.mark_skipped(
                    f"Condition '{step.condition}' not satisfied in workflow context."
                )
                logger.info(
                    "workflow_executor: step condition-skip",
                    step_id=step.step_id[:8],
                    tool=step.tool_name,
                    condition=step.condition,
                )
                return

        # ── ToolManager availability check ────────────────────────────────────
        if self._manager is None:
            step.mark_failed(
                "ToolManager is not available — workflow execution is disabled.",
                duration_ms=0.0,
            )
            failed_ids.add(step.step_id)
            logger.error(
                "workflow_executor: no ToolManager",
                step_id=step.step_id[:8],
                tool=step.tool_name,
            )
            return

        # ── Retry loop ────────────────────────────────────────────────────────
        policy = step.retry_policy
        last_error: str | None = None

        for attempt in range(policy.effective_max_attempts):
            step.mark_running()
            step_t0 = time.monotonic()

            logger.info(
                "workflow_executor: executing step",
                step_id=step.step_id[:8],
                tool=step.tool_name,
                attempt=attempt + 1,
                max_attempts=policy.effective_max_attempts,
            )

            try:
                exec_result = await self._manager.execute_tool(
                    step.tool_name,
                    step.parameters or None,
                    employee_type=employee_type,
                )
            except Exception as exc:
                duration_ms = (time.monotonic() - step_t0) * 1000
                last_error = f"Unexpected error: {exc}"
                step.mark_failed(last_error, duration_ms)
                logger.error(
                    "workflow_executor: step exception",
                    step_id=step.step_id[:8],
                    tool=step.tool_name,
                    error=last_error,
                    exc_info=True,
                )
            else:
                duration_ms = (time.monotonic() - step_t0) * 1000
                if exec_result.success:
                    step.mark_completed(exec_result.output, duration_ms)
                    step.metadata["tool_execution"] = exec_result.to_dict()
                    completed_ids.add(step.step_id)
                    self._total_executed += 1
                    self._total_succeeded += 1
                    logger.info(
                        "workflow_executor: step completed",
                        step_id=step.step_id[:8],
                        tool=step.tool_name,
                        duration_ms=round(duration_ms, 1),
                    )
                    return
                else:
                    last_error = exec_result.error or "Tool returned failure."
                    step.mark_failed(last_error, duration_ms)
                    step.metadata["tool_execution"] = exec_result.to_dict()
                    logger.warning(
                        "workflow_executor: step failed",
                        step_id=step.step_id[:8],
                        tool=step.tool_name,
                        attempt=attempt + 1,
                        error=last_error,
                    )

            # Retry delay (only if more attempts remain)
            if attempt < policy.effective_max_attempts - 1:
                await asyncio.sleep(policy.retry_delay_s)
                logger.info(
                    "workflow_executor: retrying step",
                    step_id=step.step_id[:8],
                    tool=step.tool_name,
                    next_attempt=attempt + 2,
                )

        # All attempts exhausted
        self._total_executed += 1
        self._total_failed += 1
        failed_ids.add(step.step_id)

    @staticmethod
    def _build_result(plan: WorkflowPlan, total_ms: float) -> WorkflowResult:
        """Convert the mutated plan into a structured WorkflowResult."""
        failed = [s for s in plan.steps if s.status == StepStatus.FAILED]
        error_parts = [
            f"[{s.tool_name}] {s.error or 'Unknown error.'}"
            for s in failed
            if s.error
        ]
        return WorkflowResult(
            plan_id=plan.plan_id,
            task=plan.task,
            is_successful=plan.is_successful,
            total_steps=plan.total_steps,
            completed_steps=plan.completed_steps,
            failed_steps=plan.failed_steps,
            skipped_steps=plan.skipped_steps,
            total_duration_ms=total_ms,
            steps=list(plan.steps),
            tool_usage=plan.tool_usage_summary(),
            error_summary="; ".join(error_parts) if error_parts else None,
            metadata=dict(plan.metadata),
        )

    async def health(self) -> dict[str, Any]:
        """Return a health summary for the executor."""
        return {
            "status": "healthy",
            "total_executed": self._total_executed,
            "total_succeeded": self._total_succeeded,
            "total_failed": self._total_failed,
            "tool_manager_available": self._manager is not None,
        }

    def __repr__(self) -> str:
        return (
            f"<WorkflowExecutor "
            f"executed={self._total_executed} "
            f"manager={'yes' if self._manager else 'no'}>"
        )
