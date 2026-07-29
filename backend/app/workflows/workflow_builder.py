"""WorkflowBuilder — constructs a WorkflowPlan from ranked tool candidates.

Input:  task description  +  list[RankedCandidate]
Output: WorkflowPlan

The builder supports:
- Single-step workflows  (one candidate → one step).
- Multi-step workflows   (multiple candidates → sequential dependency chain).
- Parallel groups        (candidates with identical priority → same wave,
                          no intra-group dependencies).

Dependency rules
----------------
Steps with different priorities form a linear chain (lower index step is
depended upon by the next).  Steps that share the same priority level are
placed in the same "wave" — they carry the same dependency set (all steps
from the preceding wave) so they can run in parallel.

Deterministic ordering
----------------------
Within a wave, steps are ordered by (score descending, tool_name ascending)
— the same tie-breaking as ToolRanking — so identical inputs always produce
identical plans.

Usage::

    from app.tools.tool_selector import ToolSelector
    from app.workflows.workflow_builder import WorkflowBuilder

    selector = ToolSelector()
    candidates = selector.select(task, capabilities)

    builder = WorkflowBuilder()
    plan = builder.build(task, candidates)

    for step in plan.steps:
        print(step.tool_name, step.dependencies)
"""

from __future__ import annotations

from typing import Any

from app.core.logging import get_logger
from app.tools.tool_ranking import RankedCandidate
from app.workflows.workflow_plan import WorkflowPlan
from app.workflows.workflow_step import RetryPolicy, WorkflowStep

logger = get_logger(__name__)


class WorkflowBuilder:
    """Builds a :class:`WorkflowPlan` from a ranked list of tool candidates.

    Args:
        default_retry_policy: Applied to every step unless the caller
                              supplies a per-step override.  Defaults to
                              single-attempt (no retry).
        parallel_waves:       When ``True`` (default), candidates with the
                              same rounded priority level are grouped into
                              a parallel wave.  When ``False``, all steps
                              form a strict linear chain regardless of priority.
    """

    def __init__(
        self,
        default_retry_policy: RetryPolicy | None = None,
        parallel_waves: bool = True,
    ) -> None:
        self._default_policy = default_retry_policy or RetryPolicy(
            max_attempts=1, retry_on_failure=False
        )
        self._parallel_waves = parallel_waves

    # ── Public API ────────────────────────────────────────────────────────────

    def build(
        self,
        task: str,
        candidates: list[RankedCandidate],
        *,
        step_params: dict[str, dict[str, Any]] | None = None,
        step_policies: dict[str, RetryPolicy] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> WorkflowPlan:
        """Build a :class:`WorkflowPlan` from *candidates*.

        Steps are created in ranked order.  When ``parallel_waves=True``,
        candidates sharing a priority level are grouped into a wave so
        they can run concurrently (no intra-wave dependencies).

        Args:
            task:          The original task description.
            candidates:    Ranked candidates from :class:`ToolSelector`.
            step_params:   Per-tool parameter overrides.
                           ``{"shell": {"command": "ls"}, …}``
            step_policies: Per-tool retry policy overrides.
            metadata:      Extra metadata attached to the plan.

        Returns:
            A :class:`WorkflowPlan` ready for the
            :class:`~app.workflows.workflow_executor.WorkflowExecutor`.
        """
        if not candidates:
            logger.debug(
                "workflow_builder: no candidates, returning empty plan", task=task[:80]
            )
            return WorkflowPlan(task=task, metadata=metadata or {})

        step_params = step_params or {}
        step_policies = step_policies or {}

        if self._parallel_waves:
            steps = self._build_wave_steps(candidates, step_params, step_policies)
        else:
            steps = self._build_linear_steps(candidates, step_params, step_policies)

        plan = WorkflowPlan(
            task=task,
            steps=steps,
            metadata={
                "builder": "WorkflowBuilder",
                "parallel_waves": self._parallel_waves,
                "candidate_count": len(candidates),
                **(metadata or {}),
            },
        )

        logger.info(
            "workflow_builder: plan built",
            task=task[:80],
            steps=len(steps),
            plan_id=plan.plan_id,
            parallel_waves=self._parallel_waves,
        )
        return plan

    # ── Private helpers ───────────────────────────────────────────────────────

    def _make_step(
        self,
        candidate: RankedCandidate,
        step_params: dict[str, dict[str, Any]],
        step_policies: dict[str, RetryPolicy],
        dependencies: list[str],
    ) -> WorkflowStep:
        """Create a :class:`WorkflowStep` from a :class:`RankedCandidate`.

        Args:
            candidate:    The ranked tool candidate.
            step_params:  Per-tool parameter overrides.
            step_policies: Per-tool retry policy overrides.
            dependencies: ``step_id`` values this step depends on.

        Returns:
            A fully populated :class:`WorkflowStep`.
        """
        params = dict(step_params.get(candidate.tool_name, {}))
        policy = step_policies.get(candidate.tool_name) or self._default_policy
        cap = candidate.capability

        return WorkflowStep(
            tool_name=candidate.tool_name,
            reason=candidate.reason,
            parameters=params,
            dependencies=list(dependencies),
            retry_policy=policy,
            estimated_cost=cap.estimated_cost.value if cap else "unknown",
            estimated_duration_ms=0.0,
            metadata={
                "score": round(candidate.score, 4),
                "confidence": round(candidate.confidence, 4),
                "matched_keywords": candidate.matched_keywords,
                "matched_capabilities": candidate.matched_capabilities,
                "score_breakdown": {
                    k: round(v, 4) for k, v in candidate.score_breakdown.items()
                },
            },
        )

    def _build_wave_steps(
        self,
        candidates: list[RankedCandidate],
        step_params: dict[str, dict[str, Any]],
        step_policies: dict[str, RetryPolicy],
    ) -> list[WorkflowStep]:
        """Build steps grouped by priority wave.

        Candidates are bucketed by their capability's integer priority.
        Within each bucket, steps are ordered by score descending,
        tool_name ascending (deterministic).  Each wave's steps depend
        on all steps from the previous wave.

        Args:
            candidates:   Ranked candidates (already sorted best-first).
            step_params:  Per-tool parameter overrides.
            step_policies: Per-tool retry policy overrides.

        Returns:
            Flat ordered list of :class:`WorkflowStep`.
        """
        # Group by priority; preserve intra-group sort order from candidates
        waves: dict[int, list[RankedCandidate]] = {}
        for c in candidates:
            priority = c.capability.priority if c.capability else 5
            waves.setdefault(priority, []).append(c)

        # Process waves in descending priority order (highest priority first)
        all_steps: list[WorkflowStep] = []
        prev_wave_ids: list[str] = []

        for priority in sorted(waves, reverse=True):
            wave_candidates = waves[priority]
            # Stable sort within wave: score desc, name asc
            wave_candidates.sort(key=lambda c: (-c.score, c.tool_name))

            wave_steps: list[WorkflowStep] = []
            for candidate in wave_candidates:
                step = self._make_step(
                    candidate,
                    step_params,
                    step_policies,
                    dependencies=list(prev_wave_ids),
                )
                wave_steps.append(step)

            all_steps.extend(wave_steps)
            prev_wave_ids = [s.step_id for s in wave_steps]

        return all_steps

    def _build_linear_steps(
        self,
        candidates: list[RankedCandidate],
        step_params: dict[str, dict[str, Any]],
        step_policies: dict[str, RetryPolicy],
    ) -> list[WorkflowStep]:
        """Build a strict linear chain: each step depends on the previous.

        Args:
            candidates:   Ranked candidates.
            step_params:  Per-tool parameter overrides.
            step_policies: Per-tool retry policy overrides.

        Returns:
            Ordered list of :class:`WorkflowStep`.
        """
        all_steps: list[WorkflowStep] = []
        prev_id: str | None = None

        for candidate in candidates:
            step = self._make_step(
                candidate,
                step_params,
                step_policies,
                dependencies=[prev_id] if prev_id else [],
            )
            all_steps.append(step)
            prev_id = step.step_id

        return all_steps
