"""TaskPlanner — rule-based goal decomposition engine.

The TaskPlanner converts a user's high-level natural language goal into
a structured :class:`~app.employees.task.ExecutionPlan` consisting of
ordered :class:`~app.employees.task.EmployeeTask` instances, each
assigned to the most appropriate employee type.

This Sprint 6 Phase 2 implementation uses **deterministic rule-based
planning** — keyword matching determines the goal category, and a
fixed template then specifies the task sequence and employee assignments.
No LLM is involved in planning at this stage.

Design
------
- ``plan(goal)``   — public entry point; returns a validated ExecutionPlan.
- ``_classify()``  — maps a goal string to a known category.
- ``_build_plan()``— expands a category into a task sequence template.
- ``_validate()``  — checks the produced plan for structural correctness.
- ``health()``     — returns a dict suitable for the Kernel health report.

Category → task sequence rules
-------------------------------
website    : researcher → designer → developer → marketing → ceo
api        : researcher → developer → ceo
ui         : designer → developer → ceo
research   : researcher → ceo
marketing  : marketing → ceo
unknown    : ceo

Usage::

    planner = TaskPlanner()
    plan = planner.plan("Build me a SaaS landing page.")
    for task in plan.tasks:
        print(task.assigned_employee, "—", task.title)
"""

from __future__ import annotations

import re
import uuid
from typing import Any

from app.core.logging import get_logger
from app.employees.task import (
    EmployeeTask,
    ExecutionPlan,
    TaskPriority,
    TaskStatus,
)

logger = get_logger(__name__)


# ── Category keyword maps ─────────────────────────────────────────────────────

# Each entry: category name → frozenset of lowercase keywords / phrases.
# Patterns are tested in priority order (most specific first).
_CATEGORY_KEYWORDS: list[tuple[str, frozenset[str]]] = [
    (
        "website",
        frozenset({
            "website", "web site", "landing page", "homepage", "web page",
            "web app", "webapp", "saas", "frontend", "full stack", "fullstack",
            "portal", "platform", "web application",
        }),
    ),
    (
        "api",
        frozenset({
            "api", "rest", "restful", "graphql", "endpoint", "backend",
            "microservice", "service", "webhook", "integration",
        }),
    ),
    (
        "ui",
        frozenset({
            "ui", "ux", "interface", "design", "wireframe", "mockup",
            "prototype", "component", "layout", "dashboard",
        }),
    ),
    (
        "research",
        frozenset({
            "research", "analyse", "analyze", "analysis", "investigate",
            "study", "report", "survey", "summarise", "summarize",
            "compare", "comparison", "review", "audit",
        }),
    ),
    (
        "marketing",
        frozenset({
            "marketing", "campaign", "content", "copy", "seo", "blog",
            "social", "brand", "messaging", "announcement", "launch",
            "promotion", "email", "newsletter",
        }),
    ),
]


# ── Task templates ────────────────────────────────────────────────────────────

# Each template entry is:
# (employee_type, title_template, description_template, priority, estimated_duration_min)
#
# ``{goal}`` in templates is replaced with the actual user goal at plan-build time.

_PLAN_TEMPLATES: dict[str, list[tuple[str, str, str, TaskPriority, int]]] = {
    "website": [
        (
            "researcher",
            "Research requirements",
            "Gather requirements, analyse the target audience, and research "
            "similar solutions for: {goal}",
            TaskPriority.HIGH,
            30,
        ),
        (
            "designer",
            "Design user interface",
            "Create wireframes, user flows, and a visual design for: {goal}",
            TaskPriority.HIGH,
            60,
        ),
        (
            "developer",
            "Develop frontend",
            "Implement the frontend application based on the design for: {goal}",
            TaskPriority.HIGH,
            120,
        ),
        (
            "marketing",
            "Write marketing copy",
            "Produce landing page copy, value propositions, and CTAs for: {goal}",
            TaskPriority.MEDIUM,
            45,
        ),
        (
            "ceo",
            "Review and finalise",
            "Review all deliverables, align with company strategy, and sign off on: {goal}",
            TaskPriority.CRITICAL,
            30,
        ),
    ],
    "api": [
        (
            "researcher",
            "Research API requirements",
            "Analyse use cases, data models, and integration requirements for: {goal}",
            TaskPriority.HIGH,
            30,
        ),
        (
            "developer",
            "Develop API",
            "Design and implement the API endpoints, authentication, and documentation "
            "for: {goal}",
            TaskPriority.HIGH,
            120,
        ),
        (
            "ceo",
            "Review and finalise",
            "Review the API specification and implementation against business goals "
            "for: {goal}",
            TaskPriority.CRITICAL,
            20,
        ),
    ],
    "ui": [
        (
            "designer",
            "Design interface",
            "Produce wireframes, component specs, and a visual design for: {goal}",
            TaskPriority.HIGH,
            60,
        ),
        (
            "developer",
            "Implement UI",
            "Build the UI components and interactions defined in the design for: {goal}",
            TaskPriority.HIGH,
            90,
        ),
        (
            "ceo",
            "Review and finalise",
            "Review the interface against user and business requirements for: {goal}",
            TaskPriority.CRITICAL,
            20,
        ),
    ],
    "research": [
        (
            "researcher",
            "Conduct research",
            "Gather, analyse, and synthesise information for: {goal}",
            TaskPriority.HIGH,
            60,
        ),
        (
            "ceo",
            "Review findings",
            "Review the research output and determine strategic implications for: {goal}",
            TaskPriority.CRITICAL,
            20,
        ),
    ],
    "marketing": [
        (
            "marketing",
            "Create marketing materials",
            "Develop messaging, content, and campaign assets for: {goal}",
            TaskPriority.HIGH,
            60,
        ),
        (
            "ceo",
            "Approve and launch",
            "Review marketing materials and approve the campaign for: {goal}",
            TaskPriority.CRITICAL,
            20,
        ),
    ],
    "unknown": [
        (
            "ceo",
            "Assess and plan",
            "Assess the request, determine the appropriate strategy, and define next "
            "steps for: {goal}",
            TaskPriority.CRITICAL,
            30,
        ),
    ],
}


# ── TaskPlanner ───────────────────────────────────────────────────────────────


class TaskPlanner:
    """Converts a user goal into a structured ExecutionPlan.

    The planner is stateless — each call to :meth:`plan` produces an
    independent :class:`~app.employees.task.ExecutionPlan`.

    Args:
        registered_types: Optional set of employee type names that are
                          currently registered.  When provided, validation
                          will flag tasks assigned to missing types.
                          Pass ``None`` to skip that check.
    """

    def __init__(
        self,
        registered_types: set[str] | None = None,
    ) -> None:
        self._registered_types = registered_types
        self._plans_created: int = 0

    # ── Public API ────────────────────────────────────────────────────────────

    def plan(self, goal: str) -> ExecutionPlan:
        """Convert a user goal into a validated ExecutionPlan.

        Steps:
        1. Normalise the goal string.
        2. Classify the goal into a category.
        3. Expand the category into a task sequence.
        4. Wire task dependencies (each task depends on the previous).
        5. Validate the plan.

        Args:
            goal: A natural language description of what the user wants
                  (e.g. ``"Build me a SaaS landing page."``).

        Returns:
            A :class:`~app.employees.task.ExecutionPlan` with
            ``is_valid=True`` on success or ``is_valid=False`` with
            ``errors`` populated on failure.

        Raises:
            ValueError: If ``goal`` is empty or whitespace-only.
        """
        goal = goal.strip()
        if not goal:
            raise ValueError("goal must not be empty.")

        category = self._classify(goal)
        execution_plan = self._build_plan(goal, category)
        self._validate(execution_plan)
        self._plans_created += 1

        logger.info(
            "execution plan created",
            plan_id=execution_plan.id,
            goal=goal[:80],
            category=category,
            tasks=execution_plan.total_tasks,
            is_valid=execution_plan.is_valid,
        )
        return execution_plan

    def classify(self, goal: str) -> str:
        """Return the category string for a goal without building a full plan.

        Useful for routing, filtering, and testing.

        Args:
            goal: The user goal string.

        Returns:
            One of ``"website"``, ``"api"``, ``"ui"``, ``"research"``,
            ``"marketing"``, or ``"unknown"``.
        """
        return self._classify(goal.strip())

    def update_registered_types(self, types: set[str]) -> None:
        """Update the set of registered employee types used in validation.

        Args:
            types: The complete current set of registered type names.
        """
        self._registered_types = types
        logger.debug("task planner registered types updated", types=sorted(types))

    async def health(self) -> dict[str, Any]:
        """Return a health summary for the planner.

        Compatible with the Kernel health report format.

        Returns:
            Dict with status, plan count, registered types, and category rules.
        """
        return {
            "status": "healthy",
            "plans_created": self._plans_created,
            "registered_types": (
                sorted(self._registered_types)
                if self._registered_types is not None
                else None
            ),
            "supported_categories": list(_PLAN_TEMPLATES),
        }

    # ── Classification ────────────────────────────────────────────────────────

    def _classify(self, goal: str) -> str:
        """Map a goal string to one of the known planning categories.

        Uses keyword matching on the lowercased goal.  Categories are
        tested in priority order; the first match wins.

        Args:
            goal: Normalised (stripped) goal string.

        Returns:
            Category name string.
        """
        lower = goal.lower()
        for category, keywords in _CATEGORY_KEYWORDS:
            for keyword in keywords:
                # Word-boundary-aware matching: keyword must appear as a
                # whole word or phrase (not as a substring of another word).
                pattern = r"(?<![a-z])" + re.escape(keyword) + r"(?![a-z])"
                if re.search(pattern, lower):
                    logger.debug(
                        "goal classified",
                        category=category,
                        matched_keyword=keyword,
                    )
                    return category
        logger.debug("goal classified as unknown", goal=goal[:80])
        return "unknown"

    # ── Plan building ─────────────────────────────────────────────────────────

    def _build_plan(self, goal: str, category: str) -> ExecutionPlan:
        """Expand a goal + category into an ExecutionPlan with wired dependencies.

        Args:
            goal:     The original user goal.
            category: The classified category.

        Returns:
            An :class:`ExecutionPlan` (not yet validated).
        """
        template = _PLAN_TEMPLATES.get(category, _PLAN_TEMPLATES["unknown"])
        tasks: list[EmployeeTask] = []
        previous_id: str | None = None

        for step_index, (employee, title_tmpl, desc_tmpl, priority, duration) in enumerate(
            template
        ):
            task = EmployeeTask(
                title=title_tmpl.replace("{goal}", goal),
                description=desc_tmpl.replace("{goal}", goal),
                assigned_employee=employee,
                priority=priority,
                status=TaskStatus.PENDING,
                # Each task depends on the one before it (sequential chain)
                dependencies=[previous_id] if previous_id is not None else [],
                estimated_duration=duration,
                metadata={
                    "step": step_index + 1,
                    "category": category,
                    "template_employee": employee,
                },
            )
            tasks.append(task)
            previous_id = task.id

        execution_plan = ExecutionPlan(
            goal=goal,
            tasks=tasks,
            category=category,
            metadata={
                "planner_version": "1.0",
                "planning_strategy": "rule_based",
            },
        )
        return execution_plan

    # ── Validation ────────────────────────────────────────────────────────────

    def _validate(self, plan: ExecutionPlan) -> None:
        """Validate a plan in-place, setting ``is_valid`` and ``errors``.

        Checks performed:
        1. Plan has at least one task.
        2. All task IDs are unique.
        3. All dependency IDs reference tasks that exist in the plan.
        4. Dependencies form a DAG (no cycles).
        5. Every task has a non-empty title, description, and employee.
        6. All assigned employee types are registered (if a type list was
           supplied at construction time).

        Args:
            plan: The plan to validate in-place.
        """
        errors: list[str] = []

        # 1. Non-empty
        if not plan.tasks:
            errors.append("Plan contains no tasks.")

        # 2. Unique IDs
        ids = [t.id for t in plan.tasks]
        if len(ids) != len(set(ids)):
            errors.append("Plan contains duplicate task IDs.")

        id_set = set(ids)

        for task in plan.tasks:
            # 3. Required fields
            if not task.title.strip():
                errors.append(f"Task {task.id!r} has an empty title.")
            if not task.description.strip():
                errors.append(f"Task {task.id!r} has an empty description.")
            if not task.assigned_employee.strip():
                errors.append(f"Task {task.id!r} has no assigned employee.")

            # 4. Dependency references exist
            for dep_id in task.dependencies:
                if dep_id not in id_set:
                    errors.append(
                        f"Task {task.id!r} has a dependency on unknown task ID {dep_id!r}."
                    )

            # 5. Registered type check (optional)
            if (
                self._registered_types is not None
                and task.assigned_employee
                and task.assigned_employee not in self._registered_types
            ):
                errors.append(
                    f"Task {task.id!r} is assigned to unregistered employee type "
                    f"{task.assigned_employee!r}. "
                    f"Available: {sorted(self._registered_types)}"
                )

        # 6. Cycle detection (simple DFS on the dependency graph)
        if not errors:  # only run if basics pass
            cycle_error = self._detect_cycle(plan)
            if cycle_error:
                errors.append(cycle_error)

        plan.errors = errors
        plan.is_valid = len(errors) == 0

        if errors:
            logger.warning(
                "execution plan validation failed",
                plan_id=plan.id,
                errors=errors,
            )
        else:
            logger.debug("execution plan validation passed", plan_id=plan.id)

    @staticmethod
    def _detect_cycle(plan: ExecutionPlan) -> str | None:
        """Return an error string if the dependency graph contains a cycle.

        Uses iterative DFS with a three-colour visit state.

        Args:
            plan: The plan to check.

        Returns:
            An error description string, or ``None`` if no cycle exists.
        """
        # Build adjacency: task_id → list of dependency IDs
        adj: dict[str, list[str]] = {t.id: list(t.dependencies) for t in plan.tasks}
        WHITE, GREY, BLACK = 0, 1, 2
        colour: dict[str, int] = {t.id: WHITE for t in plan.tasks}

        def dfs(node: str) -> bool:
            """Return True if a cycle is detected."""
            colour[node] = GREY
            for neighbour in adj.get(node, []):
                if neighbour not in colour:
                    continue  # external dependency (already validated above)
                if colour[neighbour] == GREY:
                    return True
                if colour[neighbour] == WHITE and dfs(neighbour):
                    return True
            colour[node] = BLACK
            return False

        for task_id in list(colour):
            if colour[task_id] == WHITE:
                if dfs(task_id):
                    return "Dependency graph contains a cycle."
        return None

    def __repr__(self) -> str:
        return (
            f"<TaskPlanner "
            f"plans_created={self._plans_created} "
            f"registered_types={self._registered_types}>"
        )
