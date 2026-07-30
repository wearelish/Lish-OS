"""TaskPlanner — goal decomposition engine with AI planning and rule-based fallback.

The TaskPlanner converts a user's high-level natural language goal into a
structured :class:`~app.employees.task.ExecutionPlan` consisting of ordered
:class:`~app.employees.task.EmployeeTask` instances, each assigned to the
most appropriate employee type.

Planning modes
--------------
AI mode (default when a RuntimeManager is supplied)
    Calls ``RuntimeManager.generate()`` with a structured JSON prompt and
    validates the response against :class:`~app.schemas.planner.ExecutionPlanSchema`.
    On any failure (generation error, invalid JSON, schema validation error)
    it automatically falls back to rule-based planning.

Rule-based mode (always available as fallback)
    Deterministic keyword-matching classifies the goal into a category, and a
    fixed template then specifies the task sequence and employee assignments.
    No LLM is involved.

Design
------
- ``plan(goal)``        — async entry point; attempts AI planning, then falls back.
- ``plan_sync(goal)``   — synchronous entry point; uses rule-based planning only.
- ``classify(goal)``    — returns the keyword-matched category (public utility).
- ``_ai_plan()``        — calls the LLM and converts the response to an ExecutionPlan.
- ``_build_prompt()``   — builds the structured JSON instruction prompt.
- ``_parse_ai_response()`` — extracts JSON, validates against the schema, converts.
- ``_classify()``       — maps a goal string to a known category.
- ``_build_plan()``     — expands a category into a task sequence template.
- ``_validate()``       — checks the produced plan for structural correctness.
- ``health()``          — returns a dict suitable for the Kernel health report.

Category → task sequence rules
-------------------------------
simple_coding        : developer (direct route for simple coding tasks)
software_development : researcher → developer → developer → ceo
website              : researcher → designer → developer → marketing → ceo
api                  : researcher → developer → ceo
ui                   : designer → developer → ceo
research             : researcher → ceo
marketing            : marketing → ceo
unknown              : ceo

Usage::

    # AI-assisted planning (falls back automatically on failure)
    planner = TaskPlanner(runtime_manager=kernel.runtime_manager)
    plan = await planner.async_plan("Build me a SaaS landing page.")

    # Rule-based only — synchronous, backwards-compatible
    planner = TaskPlanner()
    plan = planner.plan("Build me a SaaS landing page.")
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from app.core.logging import get_logger
from app.employees.task import (
    EmployeeTask,
    ExecutionPlan,
    TaskPriority,
    TaskStatus,
)

if TYPE_CHECKING:
    from app.runtime.runtime_manager import RuntimeManager

logger = get_logger(__name__)


# ── Constants ─────────────────────────────────────────────────────────────────

# Model used for AI planning when no override is provided.
_DEFAULT_PLANNING_MODEL = "qwen2.5-coder:7b"

# Temperature for planning calls — low value encourages deterministic JSON output.
_PLANNING_TEMPERATURE = 0.2

# Max tokens to request from the LLM for the planning response.
_PLANNING_MAX_TOKENS = 2048

# Known employee type names included in the prompt so the LLM uses valid values.
_KNOWN_EMPLOYEE_TYPES = ("researcher", "designer", "developer", "marketing", "ceo")

# ── Category keyword maps ─────────────────────────────────────────────────────

# Each entry: category name → frozenset of lowercase keywords / phrases.
# Patterns are tested in priority order (most specific first).
#
# ``simple_coding`` is listed first to catch direct coding requests early.
# ``software_development`` follows for more complex multi-stage projects.
_CATEGORY_KEYWORDS: list[tuple[str, frozenset[str]]] = [
    (
        "simple_coding",
        frozenset(
            {
                # Direct code creation phrases - very specific, simple tasks only
                "hello world",
                "simple function",
                "basic function", 
                "simple class",
                "basic class",
                "simple script", 
                "basic script",
                "quick function",
                "quick class",
                "quick script",
                # Very simple programming tasks
                "add two numbers",
                "factorial function",
                "fibonacci function",
                "sorting function",
                "simple calculator",
                "basic calculator",
            }
        ),
    ),
    (
        "software_development",
        frozenset(
            {
                # General software craft keywords (restored for backward compatibility)
                "code",
                "coding", 
                "program",
                "programming",
                "software",
                "implement",
                "implementation",
                "develop",
                "development",
                # Debugging & quality
                "debug",
                "debugging",
                "bug",
                "fix bug",
                "bugfix", 
                "refactor",
                "refactoring",
                "clean up code",
                "code review",
                # Testing
                "test",
                "testing",
                "unit test",
                "integration test", 
                "end-to-end test",
                "e2e test",
                "pytest",
                "jest",
                "tdd",
                "test-driven",
                # Documentation
                "docstring",
                "documentation",
                "readme",
                "docs",
                "document",
                "jsdoc",
                "sphinx",
                # Frontend (code-specific phrasing)
                "frontend development",
                "react",
                "vue", 
                "angular",
                "next.js",
                "typescript",
                "javascript", 
                "html",
                "css",
                # Complex multi-stage project keywords (moved application and microservice out to prevent conflicts)
                "project",
                "system", 
                "platform",
                "architecture",
                "framework",
                "infrastructure",
                "deployment",
                "production",
                "enterprise",
                "scalable",
                "distributed",
                # Specific complex application contexts
                "desktop application",
                "mobile application", 
                "enterprise application",
                "business application",
                # Multi-step processes
                "requirements",
                "specification", 
                "roadmap",
                "planning",
                # DevOps / infra-as-code
                "devops",
                "ci/cd",
                "pipeline",
                "dockerfile",
                "docker", 
                "kubernetes",
                "k8s",
                "terraform",
                "infrastructure as code",
                "iac",
                "ansible",
                "deployment script",
                "github actions",
                "shell script",
                "bash script",
                # Database / data layer
                "sql",
                "query",
                "schema",
                "migration",
                "database schema",
                "stored procedure",
                "orm",
                # Scripting
                "script",
                "scripting",
                "automation script",
                "python script",
                "shell",
                "cli tool",
                "command-line tool",
            }
        ),
    ),
    (
        "website",
        frozenset(
            {
                "website",
                "web site",
                "landing page",
                "homepage",
                "web page",
                "web app",
                "webapp",
                "web application",  # Added to fix test
                "saas",
                "frontend",
                "full stack",
                "fullstack",
                "portal",
                "platform",
                "web application",
            }
        ),
    ),
    (
        "api",
        frozenset(
            {
                "api",
                "rest",
                "restful", 
                "graphql",
                "endpoint",
                "backend",
                "microservice",  # Added to fix test
                "microservices", # Added to fix test
                "service",
                "webhook",
                "integration",
            }
        ),
    ),
    (
        "ui",
        frozenset(
            {
                "ui",
                "ux",
                "interface",
                "design",
                "wireframe",
                "mockup",
                "prototype",
                "component",
                "layout",
                "dashboard",
            }
        ),
    ),
    (
        "research",
        frozenset(
            {
                "research",
                "analyse",
                "analyze",
                "analysis",
                "investigate",
                "study",
                "report",
                "survey",
                "summarise",
                "summarize",
                "compare",
                "comparison",
                "review",
                "audit",
            }
        ),
    ),
    (
        "marketing",
        frozenset(
            {
                "marketing",
                "campaign",
                "content",
                "copy",
                "seo",
                "blog",
                "social",
                "brand",
                "messaging",
                "announcement",
                "launch",
                "promotion",
                "email",
                "newsletter",
            }
        ),
    ),
]


# ── Task templates ────────────────────────────────────────────────────────────

# Each template entry is:
# (employee_type, title_template, description_template, priority, estimated_duration_min)
#
# ``{goal}`` in templates is replaced with the actual user goal at plan-build time.

_PLAN_TEMPLATES: dict[str, list[tuple[str, str, str, TaskPriority, int]]] = {
    "simple_coding": [
        (
            "developer",
            "Implement the requested code",
            "Write, create, or generate the code directly for: {goal}",
            TaskPriority.HIGH,
            60,
        ),
    ],
    "software_development": [
        (
            "researcher",
            "Analyse requirements and technical scope",
            "Investigate technical requirements, define the problem space, assess "
            "existing code or systems, and produce a scoped specification for: {goal}",
            TaskPriority.HIGH,
            30,
        ),
        (
            "developer",
            "Implement the solution",
            "Write, test, and document the code or configuration required to "
            "fully address: {goal}",
            TaskPriority.CRITICAL,
            120,
        ),
        (
            "developer",
            "Review, refactor, and verify",
            "Review the implementation for correctness, performance, and style; "
            "refactor where needed; run or write tests to verify: {goal}",
            TaskPriority.HIGH,
            45,
        ),
        (
            "ceo",
            "Final review and sign-off",
            "Review the completed implementation against acceptance criteria and "
            "approve delivery for: {goal}",
            TaskPriority.CRITICAL,
            20,
        ),
    ],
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

    When a ``RuntimeManager`` is supplied the planner first attempts
    AI-assisted planning via ``RuntimeManager.generate()``.  If the LLM
    call fails, returns unparseable output, or the parsed result fails
    schema validation, it transparently falls back to the deterministic
    rule-based planner.  Without a RuntimeManager only rule-based
    planning is available.

    The planner is stateless per-call — each invocation of :meth:`plan`
    or :meth:`plan_sync` produces an independent ExecutionPlan.

    Args:
        registered_types:  Optional set of employee type names currently
                           registered.  When provided, validation will flag
                           tasks assigned to missing types.  Pass ``None``
                           to skip that check.
        runtime_manager:   Optional :class:`~app.runtime.runtime_manager.RuntimeManager`
                           instance.  When supplied, :meth:`plan` attempts
                           AI planning before falling back to rule-based.
        planning_model:    Model tag to use for planning LLM calls.
                           Defaults to ``"llama3:8b"``.
    """

    def __init__(
        self,
        registered_types: set[str] | None = None,
        runtime_manager: RuntimeManager | None = None,
        planning_model: str = _DEFAULT_PLANNING_MODEL,
    ) -> None:
        self._registered_types = registered_types
        self._runtime_manager = runtime_manager
        self._planning_model = planning_model
        self._plans_created: int = 0
        self._ai_plans_succeeded: int = 0
        self._ai_plans_fell_back: int = 0

    # ── Public API ────────────────────────────────────────────────────────────

    def plan(self, goal: str) -> ExecutionPlan:
        """Convert a user goal into a validated ExecutionPlan.

        Uses the deterministic rule-based planner.  This is the synchronous
        entry point — it is backwards-compatible with all existing callers.

        For AI-assisted planning use :meth:`async_plan`, which attempts LLM
        generation first and falls back to this method automatically.

        Args:
            goal: A natural language description of what the user wants.

        Returns:
            A validated :class:`~app.employees.task.ExecutionPlan`.

        Raises:
            ValueError: If ``goal`` is empty or whitespace-only.
        """
        goal = goal.strip()
        if not goal:
            raise ValueError("goal must not be empty.")
        return self._rule_based_plan(goal)

    async def async_plan(self, goal: str) -> ExecutionPlan:
        """Convert a user goal into a validated ExecutionPlan, using AI when available.

        Attempts AI-assisted planning via ``RuntimeManager.generate()`` when a
        RuntimeManager was supplied at construction time.  Automatically falls
        back to rule-based planning if the LLM call fails, returns unparseable
        output, or the result fails schema validation.

        Always falls back to rule-based planning when no RuntimeManager was
        supplied.

        Args:
            goal: A natural language description of what the user wants.

        Returns:
            A validated :class:`~app.employees.task.ExecutionPlan`.

        Raises:
            ValueError: If ``goal`` is empty or whitespace-only.
        """
        goal = goal.strip()
        if not goal:
            raise ValueError("goal must not be empty.")

        if self._runtime_manager is not None:
            execution_plan = await self._ai_plan(goal)
            if execution_plan is not None:
                self._validate(execution_plan)
                self._plans_created += 1
                self._ai_plans_succeeded += 1
                logger.info(
                    "execution plan created via AI",
                    plan_id=execution_plan.id,
                    goal=goal[:80],
                    tasks=execution_plan.total_tasks,
                    is_valid=execution_plan.is_valid,
                )
                return execution_plan

            # AI path failed — fall through to rule-based
            self._ai_plans_fell_back += 1
            logger.info(
                "AI planning failed; falling back to rule-based planner",
                goal=goal[:80],
            )

        return self._rule_based_plan(goal)

    def classify(self, goal: str) -> str:
        """Return the category string for a goal without building a full plan.

        Useful for routing, filtering, and testing.

        Args:
            goal: The user goal string.

        Returns:
            One of ``"software_development"``, ``"website"``, ``"api"``,
            ``"ui"``, ``"research"``, ``"marketing"``, or ``"unknown"``.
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
            Dict with status, plan count, AI stats, registered types, and
            category rules.
        """
        return {
            "status": "healthy",
            "plans_created": self._plans_created,
            "ai_plans_succeeded": self._ai_plans_succeeded,
            "ai_plans_fell_back": self._ai_plans_fell_back,
            "ai_planning_enabled": self._runtime_manager is not None,
            "planning_model": self._planning_model,
            "registered_types": (
                sorted(self._registered_types)
                if self._registered_types is not None
                else None
            ),
            "supported_categories": list(_PLAN_TEMPLATES),
        }

    # ── AI planning ───────────────────────────────────────────────────────────

    async def _ai_plan(self, goal: str) -> ExecutionPlan | None:
        """Attempt to produce an ExecutionPlan via the LLM.

        Builds a structured JSON prompt, calls ``RuntimeManager.generate()``,
        then delegates parsing and validation to ``_parse_ai_response()``.

        Args:
            goal: Normalised (stripped) user goal.

        Returns:
            A fully constructed :class:`ExecutionPlan` on success,
            or ``None`` if any step fails (so the caller can fall back).
        """
        from app.runtime.runtime import (
            GenerateRequest,  # local import avoids circularity
        )

        prompt = self._build_prompt(goal)
        try:
            request = GenerateRequest(
                model=self._planning_model,
                prompt=prompt,
                stream=False,
                options={
                    "temperature": _PLANNING_TEMPERATURE,
                    "num_predict": _PLANNING_MAX_TOKENS,
                },
            )
            response = await self._runtime_manager.generate(request)  # type: ignore[union-attr]
            raw_text = response.response
        except Exception as exc:
            logger.warning(
                "AI planning: LLM generate() call failed",
                goal=goal[:80],
                error=str(exc),
            )
            return None

        return self._parse_ai_response(goal, raw_text)

    def _build_prompt(self, goal: str) -> str:
        """Build the structured JSON instruction prompt sent to the LLM.

        The prompt instructs the model to return only a single valid JSON
        object matching the ExecutionPlanSchema shape, with no surrounding
        prose or markdown fences.

        Args:
            goal: The user goal to plan for.

        Returns:
            A fully formed prompt string.
        """
        known_types = ", ".join(f'"{t}"' for t in _KNOWN_EMPLOYEE_TYPES)
        return f"""You are an AI project planner. Your ONLY job is to output a single valid JSON object — no prose, no markdown, no code fences.

The JSON must match this exact schema:

{{
  "id": "<uuid string>",
  "goal": "<the original user goal>",
  "summary": "<one sentence describing the overall plan>",
  "created_at": "<ISO-8601 UTC datetime>",
  "metadata": {{}},
  "tasks": [
    {{
      "id": "<uuid string>",
      "title": "<short title>",
      "description": "<detailed description of what this employee must do>",
      "assigned_employee": "<one of: {known_types}>",
      "priority": "<one of: LOW, MEDIUM, HIGH, CRITICAL>",
      "status": "PENDING",
      "dependencies": ["<task id of the previous task, or empty list for first task>"]
    }}
  ]
}}

Rules:
- Each task must have a unique UUID for "id".
- "dependencies" must contain the "id" of the immediately preceding task, forming a sequential chain. The first task must have an empty list.
- "assigned_employee" must be exactly one of: {known_types}.
- "status" must always be "PENDING".
- Include only the tasks necessary to achieve the goal — typically 2 to 5 tasks.
- Output ONLY the JSON object. Do not include any explanation before or after it.

Goal: {goal}"""

    def _parse_ai_response(self, goal: str, raw_text: str) -> ExecutionPlan | None:
        """Parse and validate the LLM's raw text response.

        Steps:
        1. Extract the first JSON object from the response text (tolerates
           surrounding prose or markdown fences that the LLM may emit).
        2. Validate the parsed dict against ExecutionPlanSchema (Pydantic v2).
        3. Convert the validated schema into an ExecutionPlan dataclass.

        Args:
            goal:     The user goal (used for fallback metadata only).
            raw_text: The raw string returned by the LLM.

        Returns:
            A :class:`ExecutionPlan` on success, or ``None`` on any failure.
        """
        # Step 1 — extract JSON from the response (strip fences / prose)
        json_text = self._extract_json(raw_text)
        if json_text is None:
            logger.warning(
                "AI planning: no JSON object found in LLM response",
                goal=goal[:80],
                raw_preview=raw_text[:200],
            )
            return None

        try:
            data = json.loads(json_text)
        except json.JSONDecodeError as exc:
            logger.warning(
                "AI planning: JSON parse error",
                goal=goal[:80],
                error=str(exc),
                raw_preview=json_text[:200],
            )
            return None

        # Step 2 — validate against ExecutionPlanSchema
        try:
            from app.schemas.planner import ExecutionPlanSchema  # local import

            schema = ExecutionPlanSchema.model_validate(data)
        except Exception as exc:
            logger.warning(
                "AI planning: schema validation failed",
                goal=goal[:80],
                error=str(exc),
            )
            return None

        # Step 3 — convert schema → domain dataclass
        try:
            return self._schema_to_execution_plan(schema)
        except Exception as exc:
            logger.warning(
                "AI planning: conversion from schema to ExecutionPlan failed",
                goal=goal[:80],
                error=str(exc),
            )
            return None

    @staticmethod
    def _extract_json(text: str) -> str | None:
        """Extract the first complete JSON object from a string.

        Handles LLM responses that wrap JSON in markdown code fences
        (```json ... ```) or include leading/trailing prose.

        Args:
            text: Raw LLM output string.

        Returns:
            The extracted JSON string, or ``None`` if none was found.
        """
        # Strip markdown code fences if present
        fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
        if fence_match:
            return fence_match.group(1)

        # Find the first '{' and its matching '}' by counting braces
        start = text.find("{")
        if start == -1:
            return None
        depth = 0
        for i, ch in enumerate(text[start:], start=start):
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return text[start : i + 1]
        return None

    @staticmethod
    def _schema_to_execution_plan(schema: Any) -> ExecutionPlan:
        """Convert a validated ExecutionPlanSchema into an ExecutionPlan dataclass.

        Maps ``PlanTaskPriority`` and ``PlanTaskStatus`` enum values back to
        the domain-layer ``TaskPriority`` and ``TaskStatus`` enums.

        Args:
            schema: A validated ``ExecutionPlanSchema`` instance.

        Returns:
            An :class:`ExecutionPlan` dataclass.
        """
        from app.schemas.planner import PlanTaskPriority, PlanTaskStatus  # local import

        _priority_map: dict[str, TaskPriority] = {
            PlanTaskPriority.LOW.value: TaskPriority.LOW,
            PlanTaskPriority.MEDIUM.value: TaskPriority.MEDIUM,
            PlanTaskPriority.HIGH.value: TaskPriority.HIGH,
            PlanTaskPriority.CRITICAL.value: TaskPriority.CRITICAL,
        }
        _status_map: dict[str, TaskStatus] = {
            PlanTaskStatus.PENDING.value: TaskStatus.PENDING,
            PlanTaskStatus.IN_PROGRESS.value: TaskStatus.IN_PROGRESS,
            PlanTaskStatus.COMPLETED.value: TaskStatus.COMPLETED,
            PlanTaskStatus.FAILED.value: TaskStatus.FAILED,
            PlanTaskStatus.SKIPPED.value: TaskStatus.SKIPPED,
            PlanTaskStatus.CANCELLED.value: TaskStatus.CANCELLED,
        }

        tasks: list[EmployeeTask] = []
        for pt in schema.tasks:
            task = EmployeeTask(
                id=pt.id,
                title=pt.title,
                description=pt.description,
                assigned_employee=pt.assigned_employee,
                priority=_priority_map.get(pt.priority.value, TaskPriority.MEDIUM),
                status=_status_map.get(pt.status.value, TaskStatus.PENDING),
                dependencies=list(pt.dependencies),
                metadata={"planning_strategy": "ai"},
            )
            tasks.append(task)

        return ExecutionPlan(
            id=schema.id,
            goal=schema.goal,
            tasks=tasks,
            category="ai_generated",
            metadata={
                **schema.metadata,
                "planner_version": "2.0",
                "planning_strategy": "ai",
                "summary": schema.summary,
            },
            created_at=schema.created_at
            if isinstance(schema.created_at, datetime)
            else datetime.now(UTC),
        )

    # ── Rule-based planning ───────────────────────────────────────────────────

    def _rule_based_plan(self, goal: str) -> ExecutionPlan:
        """Run the deterministic rule-based planner.

        Used directly when no RuntimeManager is configured, and as the
        automatic fallback when AI planning fails.

        Args:
            goal: Normalised (stripped) user goal.

        Returns:
            A validated :class:`ExecutionPlan`.
        """
        category = self._classify(goal)
        execution_plan = self._build_plan(goal, category)
        self._validate(execution_plan)
        self._plans_created += 1

        logger.info(
            "execution plan created via rule-based planner",
            plan_id=execution_plan.id,
            goal=goal[:80],
            category=category,
            tasks=execution_plan.total_tasks,
            is_valid=execution_plan.is_valid,
        )
        return execution_plan

    # ── Classification ────────────────────────────────────────────────────────

    def _classify(self, goal: str) -> str:
        """Map a goal string to one of the known planning categories.

        Uses intelligent keyword matching and context analysis on the lowercased goal.  
        Categories are tested in priority order; the first match wins.
        
        Enhanced logic:
        - Detects simple, direct coding requests and routes them to Developer only
        - Identifies complex multi-stage projects requiring full workforce
        - Uses context clues like complexity indicators and scope markers

        Args:
            goal: Normalised (stripped) goal string.

        Returns:
            Category name string.
        """
        lower = goal.lower()
        
        # Enhanced simple coding detection - check for direct, simple requests
        if self._is_simple_coding_request(lower):
            logger.debug(
                "goal classified as simple coding",
                category="simple_coding",
                goal=goal[:80],
            )
            return "simple_coding"
        
        # Continue with existing category matching for complex projects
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
    
    def _is_simple_coding_request(self, goal_lower: str) -> bool:
        """Detect if this is a simple, direct coding request that can go straight to Developer.
        
        Looks for patterns like:
        - "Write a Python hello world program"  
        - "Create a function that..."
        - "Make a simple calculator"
        - "Generate a basic class for..."
        
        Avoids classifying as simple if it contains complexity indicators like:
        - "project", "system", "application"
        - "analyze", "research", "design"
        - "architecture", "scalable", "production"
        """
        
        # Complexity indicators that suggest multi-stage project
        complexity_indicators = {
            "project", "system", "application", "platform", "architecture",
            "analyze", "research", "design", "plan", "strategy", "framework",
            "infrastructure", "deployment", "production", "enterprise", 
            "scalable", "distributed", "microservice", "requirements",
            "specification", "roadmap", "planning", "integration", "ci/cd",
            "pipeline", "devops", "security", "performance", "optimization",
            "testing strategy", "documentation project", "database design",
            "full-stack", "e-commerce", "social media", "user management",
            "authentication system", "api design", "web application"
        }
        
        # If it contains complexity indicators, not a simple request
        for indicator in complexity_indicators:
            if indicator in goal_lower:
                return False
        
        # Simple coding patterns - direct creation requests for very basic tasks
        simple_patterns = [
            # Hello world is always simple
            r"hello\s+world",
            
            # Very specific simple tasks with explicit simple/basic/quick qualifiers
            r"(simple|basic|quick)\s+(calculator|function|class|script)",
            r"function\s+(that|to)\s+(add|calculate|sort|validate)\s+(two\s+numbers|factorial|fibonacci)",
            
            # Short, direct creation requests (no complex business logic)
            r"(write|create|make)\s+a\s+(simple|basic|quick)",
        ]
        
        # Check if any simple patterns match
        for pattern in simple_patterns:
            if re.search(pattern, goal_lower):
                return True
                
        # Check for very simple creation verbs with explicit simple qualifiers
        # Only for very short, explicitly simple requests
        simple_creation_patterns = [
            r"(write|create|make)\s+a\s+(simple|basic|quick)\s+(function|class|script)",
            r"(write|create|make)\s+a\s+hello\s+world",
        ]
        
        for pattern in simple_creation_patterns:
            if re.search(pattern, goal_lower):
                return True
        
        return False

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

        for step_index, (
            employee,
            title_tmpl,
            desc_tmpl,
            priority,
            duration,
        ) in enumerate(template):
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
                "planner_version": "2.0",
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
            f"ai_enabled={self._runtime_manager is not None} "
            f"registered_types={self._registered_types}>"
        )
