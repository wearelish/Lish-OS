"""ResultAggregator — structures ExecutionSummary into a final narrative response.

The ResultAggregator sits at the end of the workforce pipeline:

    TaskPlanner → TaskDispatcher → TaskExecutor → **ResultAggregator**

Its job is to convert the raw :class:`~app.employees.executor.ExecutionSummary`
(a flat list of per-task results) into an :class:`AggregatedResult` that
provides:

- A structured narrative combining all employee outputs in task order.
- Per-task attribution (which employee type produced which output).
- A human-readable summary section at the top.
- Machine-readable metadata for downstream consumers.
- Clear failure reporting when one or more tasks did not succeed.

Design
------
- :class:`AggregatedResult`   — the final structured response object.
- :class:`TaskOutput`         — a single task's attributed output.
- :class:`ResultAggregator`   — stateless aggregation logic.

The aggregator is deliberately stateless: each call to
:meth:`ResultAggregator.aggregate` produces an independent result.
Health counters accumulate across calls for Kernel health reporting.

Usage::

    aggregator = ResultAggregator()

    exec_summary = await executor.execute(dispatch_summary)
    result = aggregator.aggregate(exec_summary, plan_goal="Research AI trends")

    print(result.narrative)       # combined employee outputs
    print(result.is_successful)   # True when all tasks succeeded
    for task_out in result.task_outputs:
        print(task_out.employee_type, task_out.output[:80])
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from app.core.logging import get_logger

logger = get_logger(__name__)


# ── Value objects ──────────────────────────────────────────────────────────────


@dataclass
class TaskOutput:
    """A single task's output with full attribution metadata.

    Attributes:
        task_id:        Executor-level task UUID.
        dispatch_id:    Original plan task UUID (from DispatchResult).
        task_title:     Short task title for display.
        employee_type:  Employee type that produced this output.
        output:         Text output produced by the employee.
        status:         ``"SUCCESS"``, ``"FAILED"``, or ``"SKIPPED"``.
        error:          Error message if status is FAILED; ``None`` otherwise.
        duration_ms:    Wall-clock execution time for this task.
        retries:        Number of retries performed.
        metadata:       Forwarded metadata from the execution result.
    """

    task_id: str
    dispatch_id: str
    task_title: str
    employee_type: str | None
    output: str
    status: str
    error: str | None
    duration_ms: float
    retries: int
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def is_successful(self) -> bool:
        """``True`` when this task completed successfully."""
        return self.status == "SUCCESS"

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "dispatch_id": self.dispatch_id,
            "task_title": self.task_title,
            "employee_type": self.employee_type,
            "output": self.output,
            "status": self.status,
            "error": self.error,
            "duration_ms": self.duration_ms,
            "retries": self.retries,
            "metadata": self.metadata,
        }


@dataclass
class AggregatedResult:
    """The final structured response from the workforce pipeline.

    Attributes:
        goal:              The original user goal string.
        narrative:         Combined employee outputs formatted as a readable
                           narrative response.  Each section is attributed
                           to the employee type that produced it.
        task_outputs:      Per-task attributed outputs in execution order.
        is_successful:     ``True`` if every executed task succeeded.
        total_tasks:       Total number of tasks in the execution.
        successful_count:  Tasks that completed with SUCCESS status.
        failed_count:      Tasks that ended with FAILED status.
        skipped_count:     Tasks that were SKIPPED.
        total_duration_ms: Aggregate wall-clock time across all tasks.
        error_summary:     Human-readable summary of failures; ``None``
                           when all tasks succeeded.
        metadata:          Machine-readable aggregation metadata.
        aggregated_at:     UTC timestamp when this result was produced.
    """

    goal: str
    narrative: str
    task_outputs: list[TaskOutput]
    is_successful: bool
    total_tasks: int
    successful_count: int
    failed_count: int
    skipped_count: int
    total_duration_ms: float
    error_summary: str | None
    metadata: dict[str, Any] = field(default_factory=dict)
    aggregated_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation."""
        return {
            "goal": self.goal,
            "narrative": self.narrative,
            "task_outputs": [t.to_dict() for t in self.task_outputs],
            "is_successful": self.is_successful,
            "total_tasks": self.total_tasks,
            "successful_count": self.successful_count,
            "failed_count": self.failed_count,
            "skipped_count": self.skipped_count,
            "total_duration_ms": self.total_duration_ms,
            "error_summary": self.error_summary,
            "metadata": self.metadata,
            "aggregated_at": self.aggregated_at.isoformat(),
        }

    def __repr__(self) -> str:
        return (
            f"<AggregatedResult goal={self.goal[:40]!r} "
            f"tasks={self.total_tasks} "
            f"success={self.successful_count} "
            f"failed={self.failed_count}>"
        )


# ── ResultAggregator ───────────────────────────────────────────────────────────


class ResultAggregator:
    """Converts an ExecutionSummary into a structured AggregatedResult.

    The aggregator is stateless per call.  Health counters (``total_aggregated``,
    ``successful_aggregations``, ``failed_aggregations``) accumulate across
    calls for Kernel health reporting.

    Narrative format
    ----------------
    When all tasks succeed, the narrative is::

        # <Goal>

        ## <Task Title> · <Employee Type>
        <Employee output>

        ## <Task Title> · <Employee Type>
        <Employee output>

    When tasks fail, failed sections are marked and an error summary is
    appended at the end.
    """

    def __init__(self) -> None:
        self._total_aggregated: int = 0
        self._successful_aggregations: int = 0
        self._failed_aggregations: int = 0

    # ── Public API ─────────────────────────────────────────────────────────────

    def aggregate(
        self,
        exec_summary: Any,
        plan_goal: str = "",
        plan_metadata: dict[str, Any] | None = None,
    ) -> AggregatedResult:
        """Aggregate an ExecutionSummary into a structured AggregatedResult.

        Args:
            exec_summary:   A :class:`~app.employees.executor.ExecutionSummary`
                            produced by the TaskExecutor.
            plan_goal:      The original user goal string.  Used as the
                            narrative title and stored on the result.
            plan_metadata:  Optional metadata from the ExecutionPlan (category,
                            planner_version, etc.) to include on the result.

        Returns:
            An :class:`AggregatedResult` with narrative, per-task outputs,
            and aggregate statistics.
        """
        task_outputs = self._build_task_outputs(exec_summary)
        narrative = self._build_narrative(plan_goal, task_outputs)
        error_summary = self._build_error_summary(task_outputs)
        is_successful = exec_summary.is_fully_successful
        tool_stats = self._build_tool_stats(task_outputs)

        result = AggregatedResult(
            goal=plan_goal,
            narrative=narrative,
            task_outputs=task_outputs,
            is_successful=is_successful,
            total_tasks=exec_summary.total_tasks,
            successful_count=exec_summary.successful_count,
            failed_count=exec_summary.failed_count,
            skipped_count=exec_summary.skipped_count,
            total_duration_ms=exec_summary.total_duration_ms,
            error_summary=error_summary,
            metadata={
                "plan_id": exec_summary.plan_id,
                **(plan_metadata or {}),
                **tool_stats,
            },
        )

        self._total_aggregated += 1
        if is_successful:
            self._successful_aggregations += 1
        else:
            self._failed_aggregations += 1

        logger.info(
            "result aggregated",
            plan_id=exec_summary.plan_id,
            goal=plan_goal[:80],
            total_tasks=result.total_tasks,
            successful=result.successful_count,
            failed=result.failed_count,
            is_successful=is_successful,
        )
        return result

    async def health(self) -> dict[str, Any]:
        """Return a health summary for the aggregator.

        Returns:
            Dict compatible with the Kernel health report format.
        """
        return {
            "status": "healthy",
            "total_aggregated": self._total_aggregated,
            "successful_aggregations": self._successful_aggregations,
            "failed_aggregations": self._failed_aggregations,
        }

    # ── Private helpers ────────────────────────────────────────────────────────

    @staticmethod
    def _build_task_outputs(exec_summary: Any) -> list[TaskOutput]:
        """Convert ExecutionResult list into TaskOutput list."""
        outputs: list[TaskOutput] = []
        for r in exec_summary.results:
            error_msg: str | None = None
            if r.error is not None:
                error_msg = r.error.message
            outputs.append(
                TaskOutput(
                    task_id=r.task_id,
                    dispatch_id=r.dispatch_task_id,
                    task_title=r.task_title,
                    employee_type=r.employee_type,
                    output=r.output,
                    status=r.status.name,
                    error=error_msg,
                    duration_ms=r.duration_ms,
                    retries=r.retries,
                    metadata=dict(r.metadata),
                )
            )
        return outputs

    @staticmethod
    def _build_narrative(goal: str, task_outputs: list[TaskOutput]) -> str:
        """Build the human-readable narrative from task outputs.

        Successful tasks contribute their output as labelled sections.
        Failed tasks contribute an error notice.
        Skipped tasks are omitted unless all tasks were skipped.
        """
        sections: list[str] = []

        if goal:
            sections.append(f"# {goal}")

        successful = [t for t in task_outputs if t.is_successful and t.output.strip()]
        failed = [t for t in task_outputs if t.status == "FAILED"]

        if successful:
            for t in successful:
                employee_label = t.employee_type or "employee"
                header = f"## {t.task_title} · {employee_label.capitalize()}"
                sections.append(f"{header}\n{t.output.strip()}")

        if failed:
            failure_lines = ["\n## Failures"]
            for t in failed:
                msg = t.error or "Unknown error."
                failure_lines.append(f"- **{t.task_title}** ({t.employee_type}): {msg}")
            sections.append("\n".join(failure_lines))

        if not successful and not failed:
            sections.append(
                "No tasks were executed. "
                "All tasks were skipped due to dispatch failures or invalid plan."
            )

        return "\n\n".join(sections)

    @staticmethod
    def _build_tool_stats(task_outputs: list[TaskOutput]) -> dict[str, Any]:
        """Extract and aggregate tool execution statistics from task metadata.

        Each ``TaskOutput.metadata`` may contain a ``"tool_executions"`` list
        populated by :meth:`~app.employees.base_employee.BaseEmployee.execute_tool`.
        This method collects all records across tasks and produces summary
        statistics suitable for inclusion in :attr:`AggregatedResult.metadata`.

        Args:
            task_outputs: The per-task outputs from the execution.

        Returns:
            A dict with keys:
            - ``tool_executions``:       Flat list of all tool execution dicts.
            - ``tool_execution_count``:  Total number of tool calls.
            - ``tool_success_count``:    Number that succeeded.
            - ``tool_failure_count``:    Number that failed.
            - ``tool_avg_duration_ms``:  Average wall-clock time, or 0.0.
        """
        all_executions: list[dict[str, Any]] = []
        for task_out in task_outputs:
            execs = task_out.metadata.get("tool_executions")
            if execs and isinstance(execs, list):
                all_executions.extend(execs)

        if not all_executions:
            return {
                "tool_executions": [],
                "tool_execution_count": 0,
                "tool_success_count": 0,
                "tool_failure_count": 0,
                "tool_avg_duration_ms": 0.0,
            }

        success_count = sum(1 for e in all_executions if e.get("success"))
        failure_count = len(all_executions) - success_count
        durations = [e.get("execution_time_ms", 0.0) for e in all_executions]
        avg_duration = sum(durations) / len(durations) if durations else 0.0

        return {
            "tool_executions": all_executions,
            "tool_execution_count": len(all_executions),
            "tool_success_count": success_count,
            "tool_failure_count": failure_count,
            "tool_avg_duration_ms": round(avg_duration, 2),
        }

    @staticmethod
    def _build_error_summary(task_outputs: list[TaskOutput]) -> str | None:
        """Build a concise error summary string, or ``None`` if all succeeded."""
        failed = [t for t in task_outputs if t.status == "FAILED"]
        if not failed:
            return None
        parts = [f"[{t.task_title}] {t.error or 'Unknown error.'}" for t in failed]
        return "; ".join(parts)

    # ── Workflow aggregation extension ─────────────────────────────────────────────
    # Appended in Sprint 10B — additive only, no existing methods changed.

    def aggregate_with_workflow(
        self,
        exec_summary: Any,
        workflow_result: Any,
        plan_goal: str = "",
        plan_metadata: dict[str, Any] | None = None,
    ) -> AggregatedResult:
        """Aggregate an ExecutionSummary together with a WorkflowResult.

        Calls :meth:`aggregate` for the base result, then merges workflow
        metadata into :attr:`AggregatedResult.metadata` under the
        ``"workflow"`` key.  The existing response format is preserved.

        Args:
            exec_summary:    An :class:`~app.employees.executor.ExecutionSummary`.
            workflow_result: A :class:`~app.workflows.workflow_executor.WorkflowResult`.
            plan_goal:       The original user goal string.
            plan_metadata:   Optional ExecutionPlan metadata.

        Returns:
            An :class:`AggregatedResult` enriched with workflow metadata.
        """
        result = self.aggregate(exec_summary, plan_goal, plan_metadata)
        result.metadata["workflow"] = self._build_workflow_metadata(workflow_result)
        return result

    @staticmethod
    def _build_workflow_metadata(workflow_result: Any) -> dict[str, Any]:
        """Extract summary metadata from a WorkflowResult.

        Args:
            workflow_result: A
                :class:`~app.workflows.workflow_executor.WorkflowResult`.

        Returns:
            A dict with total_steps, completed_steps, failed_steps,
            skipped_steps, total_duration_ms, tool_usage, error_summary,
            and a per_step list.
        """
        per_step = []
        for step in workflow_result.steps:
            per_step.append(
                {
                    "step_id": step.step_id,
                    "tool_name": step.tool_name,
                    "status": step.status.name,
                    "attempts": step.attempts,
                    "duration_ms": step.duration_ms,
                    "error": step.error,
                    "reason": step.reason,
                }
            )
        return {
            "plan_id": workflow_result.plan_id,
            "is_successful": workflow_result.is_successful,
            "total_steps": workflow_result.total_steps,
            "completed_steps": workflow_result.completed_steps,
            "failed_steps": workflow_result.failed_steps,
            "skipped_steps": workflow_result.skipped_steps,
            "total_duration_ms": round(workflow_result.total_duration_ms, 1),
            "tool_usage": workflow_result.tool_usage,
            "error_summary": workflow_result.error_summary,
            "per_step": per_step,
        }
