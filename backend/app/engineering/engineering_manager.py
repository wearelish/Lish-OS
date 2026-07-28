"""EngineeringManager — top-level orchestrator for autonomous engineering sessions.

The EngineeringManager is the public entry point for the Autonomous
Engineering Engine introduced in Sprint 17.  It owns the full lifecycle of
an engineering session:

1. GoalInterpreter   — classify the goal, estimate complexity.
2. Repository Intelligence (optional) — load repository context.
3. Persistent Memory (optional) — retrieve relevant past sessions.
4. AI Planner        — decompose the goal into an ExecutionPlan.
5. CollaborationManager — execute the plan via multi-agent collaboration.
6. ExecutionSupervisor — track worker progress, handle retries.
7. ValidationEngine  — automated quality checks.
8. EngineeringReporter — generate the final structured report.
9. Memory persistence — store session outcomes for future reference.

Design
------
- One EngineeringSession per ``start()`` call (no shared mutable state).
- Sessions are stored in an in-memory dict keyed by session_id.
- Kernel subsystems are injected at construction.
- No architecture changes to any existing module.
- The CollaborationManager is *reused* as-is for multi-agent execution.

Memory namespace
----------------
Sessions, strategies, and validation history are stored under the
``"engineering"`` namespace in the MemoryManager.
"""

from __future__ import annotations

import time
import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from app.core.logging import get_logger
from app.engineering.engineering_reporter import EngineeringReporter
from app.engineering.engineering_session import (
    EngineeringSession,
    EngineeringStage,
    EngineeringStatus,
)
from app.engineering.execution_supervisor import ExecutionSupervisor
from app.engineering.goal_interpreter import GoalInterpreter
from app.engineering.validation_engine import ValidationEngine

if TYPE_CHECKING:
    from app.collaboration.collaboration_manager import CollaborationManager
    from app.employees.planner import TaskPlanner
    from app.git_engine.git_manager import GitManager
    from app.github_engine.github_manager import GitHubManager
    from app.knowledge.manager import KnowledgeMemoryManager
    from app.memory.memory_manager import MemoryManager

logger = get_logger(__name__)

_MEMORY_NAMESPACE = "engineering"


class EngineeringManager:
    """Orchestrates end-to-end autonomous software engineering sessions.

    Args:
        task_planner:          Live TaskPlanner from the Kernel.
        collaboration_manager: Live CollaborationManager from the Kernel.
        memory_manager:        Optional MemoryManager for history persistence.
        knowledge_manager:     Optional KnowledgeMemoryManager for repo context.
        project_root:          Optional filesystem path for ValidationEngine.
    """

    def __init__(
        self,
        task_planner: TaskPlanner,
        collaboration_manager: CollaborationManager,
        memory_manager: MemoryManager | None = None,
        knowledge_manager: KnowledgeMemoryManager | None = None,
        project_root: str | None = None,
        git_manager: GitManager | None = None,
    ) -> None:
        self._task_planner = task_planner
        self._collaboration_manager = collaboration_manager
        self._memory_manager = memory_manager
        self._knowledge_manager = knowledge_manager
        self._project_root = project_root
        self._git_manager = git_manager
        self._github_manager: GitHubManager | None = None

        self._sessions: dict[str, EngineeringSession] = {}
        self._interpreter = GoalInterpreter()
        self._reporter = EngineeringReporter()
        self._total_sessions: int = 0
        self._successful_sessions: int = 0
        self._failed_sessions: int = 0

    # ── Public API ────────────────────────────────────────────────────────────

    async def start(
        self,
        goal: str,
        *,
        session_id: str | None = None,
        metadata: dict[str, Any] | None = None,
        run_tests: bool = False,
    ) -> EngineeringSession:
        """Start a new autonomous engineering session for ``goal``.

        Pipeline phases
        ---------------
        1. GOAL_INTERPRETATION   — classify the goal.
        2. MEMORY_RETRIEVAL      — fetch relevant past sessions.
        3. PLANNING              — decompose into tasks via TaskPlanner.
        4. AGENT_COLLABORATION   — execute via CollaborationManager.
        5. EXECUTION_SUPERVISION — track and sync worker progress.
        6. VALIDATION            — automated quality checks.
        7. REPORT_GENERATION     — build the final report.

        Args:
            goal:       Natural-language engineering goal.
            session_id: Optional ID (auto-generated if not supplied).
            metadata:   Arbitrary caller metadata.
            run_tests:  Whether to run the test suite during validation.

        Returns:
            The fully populated :class:`EngineeringSession`.
        """
        sid = session_id or str(uuid.uuid4())
        session = EngineeringSession(
            session_id=sid,
            goal=goal.strip(),
            metadata=metadata or {},
        )
        self._sessions[sid] = session
        self._total_sessions += 1

        logger.info(
            "engineering session created",
            session_id=sid,
            goal=goal[:80],
        )

        wall_start = time.monotonic()
        session.started_at = datetime.now(UTC)

        try:
            await self._run_session(session, run_tests=run_tests)
        except Exception as exc:
            session.status = EngineeringStatus.FAILED
            session.error = str(exc)
            session.completed_at = datetime.now(UTC)
            session.wall_duration_ms = (time.monotonic() - wall_start) * 1000
            self._failed_sessions += 1
            logger.error(
                "engineering session failed",
                session_id=sid,
                error=str(exc),
                exc_info=True,
            )
        finally:
            if session.wall_duration_ms == 0.0:
                session.wall_duration_ms = (time.monotonic() - wall_start) * 1000

        return session

    def get_session(self, session_id: str) -> EngineeringSession | None:
        """Return the session for ``session_id``, or ``None``."""
        return self._sessions.get(session_id)

    def list_sessions(self) -> list[EngineeringSession]:
        """Return all sessions in creation order."""
        return list(self._sessions.values())

    async def health(self) -> dict[str, Any]:
        """Return a health summary for the engineering manager."""
        return {
            "status": "healthy",
            "total_sessions": self._total_sessions,
            "successful_sessions": self._successful_sessions,
            "failed_sessions": self._failed_sessions,
            "active_sessions": sum(
                1 for s in self._sessions.values() if not s.is_terminal
            ),
            "git_engine": self._git_manager is not None,
        }

    # ── Git Engine integration ─────────────────────────────────────────────

    async def create_branch(
        self,
        repository: str,
        branch: str,
        *,
        from_branch: str | None = None,
    ) -> dict[str, Any]:
        """Ask the Git Engine to create a new branch.

        Args:
            repository:  Path to the repository root.
            branch:      New branch name.
            from_branch: Base ref.  Defaults to HEAD.

        Returns:
            Serialised :class:`~app.git_engine.models.BranchResult` dict,
            or an error dict when the Git Engine is unavailable.
        """
        if self._git_manager is None:
            return {
                "success": False,
                "error": "Git Engine not available.",
                "branch": branch,
            }
        result = await self._git_manager.create_and_checkout(
            repository, branch, from_branch=from_branch
        )
        return result.to_dict()

    async def generate_diff(self, repository: str) -> dict[str, Any]:
        """Ask the Git Engine to generate a full diff of all changes.

        Args:
            repository: Path to the repository root.

        Returns:
            Serialised :class:`~app.git_engine.models.DiffResult` dict,
            or an error dict when the Git Engine is unavailable.
        """
        if self._git_manager is None:
            return {
                "is_empty": True,
                "error": "Git Engine not available.",
                "content": "",
            }
        result = await self._git_manager.generate_diff(repository, diff_type="full")
        return result.to_dict()

    async def prepare_commit(
        self, repository: str, message: str | None = None
    ) -> dict[str, Any]:
        """Ask the Git Engine to generate a commit message.

        Does **not** execute the commit.  Call :meth:`commit_changes` to
        actually commit.

        Args:
            repository: Path to the repository root.
            message:    Explicit message.  Auto-generated when ``None``.

        Returns:
            ``{"message": str}`` dict.
        """
        if self._git_manager is None:
            return {"message": message or "chore: update repository"}
        if not message:
            message = await self._git_manager.prepare_commit_message(repository)
        return {"message": message}

    async def commit_changes(
        self,
        repository: str,
        message: str = "",
        *,
        author_name: str = "",
        author_email: str = "",
    ) -> dict[str, Any]:
        """Ask the Git Engine to commit all staged changes.

        Args:
            repository:   Path to the repository root.
            message:      Commit message.  Auto-generated when empty.
            author_name:  Override author name.
            author_email: Override author email.

        Returns:
            Serialised :class:`~app.git_engine.models.CommitResult` dict,
            or an error dict when the Git Engine is unavailable.
        """
        if self._git_manager is None:
            return {
                "success": False,
                "error": "Git Engine not available.",
                "hash": "",
            }
        result = await self._git_manager.prepare_commit(repository, message or None)
        return result.to_dict()

    def set_github_manager(self, github_manager: "GitHubManager") -> None:
        """Inject the GitHubManager after construction.

        Called by the Kernel after both the EngineeringManager and the
        GitHubManager have been initialised.

        Args:
            github_manager: Live :class:`GitHubManager` instance.
        """
        self._github_manager = github_manager

    async def push_branch(
        self,
        repository: str,
        branch: str,
        *,
        remote: str = "origin",
    ) -> dict[str, Any]:
        """Push a local branch to the configured remote.

        Delegates to the GitHub Engine.  Returns a structured error dict
        when the GitHub Engine is unavailable rather than raising.

        Args:
            repository: Absolute path to the local repository root.
            branch:     Branch name to push.
            remote:     Remote name (default ``"origin"``).

        Returns:
            Serialised :class:`~app.github_engine.models.PushResult` dict,
            or an error dict when the GitHub Engine is unavailable.
        """
        if self._github_manager is None:
            return {
                "success": False,
                "error": "GitHub Engine not available.",
                "branch": branch,
                "remote": remote,
                "commit_hash": "",
            }
        try:
            result = await self._github_manager.push_branch(
                repository, branch, remote=remote
            )
            return result.to_dict()
        except Exception as exc:
            return {
                "success": False,
                "error": str(exc),
                "branch": branch,
                "remote": remote,
                "commit_hash": "",
            }

    async def open_pull_request(
        self,
        owner: str,
        repository_name: str,
        *,
        repository_path: str = "",
        head: str,
        base: str,
        title_override: str = "",
        preamble: str = "",
        draft: bool = False,
    ) -> dict[str, Any]:
        """Push the head branch then open a pull request.

        This is the high-level Engineering integration point.  It
        combines ``push_branch`` (via GitHubManager) with
        ``create_pull_request`` to complete the full delivery workflow::

            Create Branch → Generate Code → Run Tests
            → Commit Changes → Push Branch → Create PR

        The push step uses the ``repository_path`` for the local git push.
        The PR step uses ``owner`` + ``repository_name`` for the GitHub API.

        Args:
            owner:            GitHub organisation or username.
            repository_name:  Repository name on GitHub.
            repository_path:  Absolute path to the local repository.
                              Used to read commit history, diff, and push.
            head:             Head branch (source of changes).
            base:             Base branch (merge target, e.g. ``"main"``).
            title_override:   Override the auto-generated PR title.
            preamble:         Custom text prepended to the PR description.
            draft:            Create as a draft PR.

        Returns:
            Serialised :class:`~app.github_engine.models.PullRequestResult`
            dict, or an error dict when the GitHub Engine is unavailable.
        """
        if self._github_manager is None:
            return {
                "success": False,
                "error": "GitHub Engine not available.",
                "number": 0,
                "url": "",
            }

        # Step 1: Push the branch
        push_result = await self.push_branch(
            repository_path or "", head, remote="origin"
        )
        if not push_result.get("success", False):
            return {
                "success": False,
                "error": f"Push failed: {push_result.get('error', 'unknown')}",
                "number": 0,
                "url": "",
                "push": push_result,
            }

        # Step 2: Load commit history and diff for PR body
        commits = None
        diff = None
        if repository_path and self._git_manager is not None:
            try:
                commits = await self._git_manager.history(repository_path, limit=20)
                diff_result = await self._git_manager.generate_diff(
                    repository_path, diff_type="full"
                )
                diff = diff_result
            except Exception:
                pass  # non-fatal — PR will have minimal body

        # Step 3: Create the pull request
        try:
            pr_result = await self._github_manager.create_pull_request(
                owner,
                repository_name,
                head=head,
                base=base,
                commits=commits,
                diff=diff,
                title_override=title_override,
                preamble=preamble,
                draft=draft,
                apply_labels=True,
            )
            result_dict = pr_result.to_dict()
            result_dict["push"] = push_result
            return result_dict
        except Exception as exc:
            return {
                "success": False,
                "error": str(exc),
                "number": 0,
                "url": "",
                "push": push_result,
            }

    # ── Session pipeline ──────────────────────────────────────────────────────

    async def _run_session(
        self, session: EngineeringSession, *, run_tests: bool = False
    ) -> None:
        """Execute the full engineering pipeline for a session."""

        # ── Phase 1: Goal interpretation ──────────────────────────────────────
        session.status = EngineeringStatus.INTERPRETING
        stage = session.start_stage(EngineeringStage.GOAL_INTERPRETATION)
        try:
            interpretation = self._interpreter.interpret(session.goal)
            session.interpretation = interpretation
            session.finish_stage(
                stage,
                success=True,
                summary=(
                    f"Category: {interpretation.category.value}, "
                    f"Complexity: {interpretation.complexity.value}"
                ),
                category=interpretation.category.value,
                complexity=interpretation.complexity.value,
                agents=interpretation.required_agents,
                estimated_duration_min=interpretation.estimated_duration_min,
            )
        except Exception as exc:
            session.finish_stage(
                stage,
                success=False,
                error=str(exc),
                summary="Goal interpretation failed.",
            )
            raise RuntimeError(f"Goal interpretation failed: {exc}") from exc

        # ── Phase 2: Memory retrieval ─────────────────────────────────────────
        stage = session.start_stage(EngineeringStage.MEMORY_RETRIEVAL)
        memory_context: str = ""
        try:
            if self._memory_manager is not None:
                try:
                    search_result = await self._memory_manager.search(
                        session.goal[:200],
                        namespace=_MEMORY_NAMESPACE,
                        limit=5,
                    )
                    memory_context = (
                        "\n".join(r.content for r in search_result.entries)
                        if search_result.entries
                        else ""
                    )
                except Exception:
                    memory_context = ""  # non-fatal
            session.finish_stage(
                stage,
                success=True,
                summary=f"Memory context retrieved ({len(memory_context)} chars).",
                memory_chars=len(memory_context),
            )
        except Exception as exc:
            session.finish_stage(
                stage, success=True, summary="Memory retrieval skipped.", error=str(exc)
            )

        # ── Phase 3: Planning ─────────────────────────────────────────────────
        session.status = EngineeringStatus.PLANNING
        stage = session.start_stage(EngineeringStage.PLANNING)

        # Enrich the goal with engineering category context for better planning
        enriched_goal = session.goal
        if session.interpretation:
            cat = session.interpretation.category.value
            enriched_goal = f"[{cat}] {session.goal}"

        try:
            if hasattr(self._task_planner, "async_plan"):
                execution_plan = await self._task_planner.async_plan(enriched_goal)
            else:
                execution_plan = self._task_planner.plan(enriched_goal)

            session.finish_stage(
                stage,
                success=True,
                summary=(
                    f"Plan created: {execution_plan.total_tasks} tasks, "
                    f"category: {getattr(execution_plan, 'category', 'unknown')}"
                ),
                plan_id=getattr(execution_plan, "id", ""),
                plan_category=getattr(execution_plan, "category", ""),
                total_tasks=execution_plan.total_tasks,
            )
        except Exception as exc:
            session.finish_stage(
                stage, success=False, error=str(exc), summary="Planning failed."
            )
            raise RuntimeError(f"Planning failed: {exc}") from exc

        # ── Phase 4: Agent collaboration ──────────────────────────────────────
        session.status = EngineeringStatus.EXECUTING
        stage = session.start_stage(EngineeringStage.AGENT_COLLABORATION)
        try:
            collab_session = await self._collaboration_manager.start(
                enriched_goal,
                session_id=session.session_id,
                metadata={
                    "engineering_session_id": session.session_id,
                    "category": session.interpretation.category.value
                    if session.interpretation
                    else "",
                    "complexity": session.interpretation.complexity.value
                    if session.interpretation
                    else "",
                },
            )
            session.finish_stage(
                stage,
                success=collab_session.status.name == "COMPLETED",
                summary=(
                    f"Collaboration {collab_session.status.name}: "
                    f"{len(collab_session.tasks)} tasks."
                ),
                collaboration_id=collab_session.collaboration_id,
                collaboration_status=collab_session.status.name,
                total_tasks=len(collab_session.tasks),
            )
            # Store collaboration_id for report reference
            session.metadata["collaboration_id"] = collab_session.collaboration_id
        except Exception as exc:
            session.finish_stage(
                stage,
                success=False,
                error=str(exc),
                summary="Agent collaboration failed.",
            )
            raise RuntimeError(f"Agent collaboration failed: {exc}") from exc

        # ── Phase 5: Execution supervision sync ───────────────────────────────
        stage = session.start_stage(EngineeringStage.EXECUTION_SUPERVISION)
        supervisor = ExecutionSupervisor(session.session_id)

        try:
            # Sync supervisor with collaboration results
            for task in collab_session.tasks:
                wp = supervisor.register_worker(
                    worker_type=task.employee_type,
                    task_id=task.id,
                    task_title=task.title,
                )
                from app.collaboration.task_coordinator import CollaborationTaskStatus

                if task.status == CollaborationTaskStatus.SUCCESS:
                    supervisor.start_task(wp.worker_id)
                    supervisor.complete_task(wp.worker_id, output=task.output or "")
                    session.completed_tasks.append(task.id)
                elif task.status == CollaborationTaskStatus.FAILED:
                    supervisor.start_task(wp.worker_id)
                    supervisor.fail_task(
                        wp.worker_id, error=task.error or "Unknown error"
                    )
                    session.failed_tasks.append(
                        {
                            "task_id": task.id,
                            "title": task.title,
                            "error": task.error or "Unknown error",
                        }
                    )

            session.workers = {wp.worker_id: wp for wp in supervisor.list_workers()}
            session.retries = supervisor.snapshot().total_retries

            supervisor_state = supervisor.snapshot()
            session.finish_stage(
                stage,
                success=True,
                summary=(
                    f"Supervisor: {supervisor_state.completed_workers} completed, "
                    f"{supervisor_state.failed_workers} failed."
                ),
                completed=supervisor_state.completed_workers,
                failed=supervisor_state.failed_workers,
                retries=supervisor_state.total_retries,
            )
        except Exception as exc:
            session.finish_stage(
                stage, success=False, error=str(exc), summary="Supervision sync failed."
            )
            logger.warning(
                "engineering: supervision sync failed (non-fatal)", error=str(exc)
            )

        # ── Phase 6: Validation ───────────────────────────────────────────────
        session.status = EngineeringStatus.VALIDATING
        stage = session.start_stage(EngineeringStage.VALIDATION)
        try:
            validator = ValidationEngine(
                project_root=self._project_root,
                run_tests=run_tests,
            )
            validation_result = await validator.validate(
                session.session_id,
                files_modified=session.files_modified,
                goal_category=session.interpretation.category.value
                if session.interpretation
                else "",
            )
            session.validation_result = validation_result
            session.finish_stage(
                stage,
                success=validation_result.is_passing,
                summary=validation_result.summary,
                passed_checks=validation_result.passed_checks,
                failed_checks=validation_result.failed_checks,
            )
        except Exception as exc:
            session.finish_stage(
                stage, success=False, error=str(exc), summary="Validation failed."
            )
            logger.warning("engineering: validation failed (non-fatal)", error=str(exc))

        # ── Phase 7: Report generation ────────────────────────────────────────
        session.status = EngineeringStatus.REPORTING
        stage = session.start_stage(EngineeringStage.REPORT_GENERATION)
        try:
            session.wall_duration_ms = (
                time.monotonic()
                - (
                    session.started_at.timestamp()
                    if session.started_at
                    else time.monotonic()
                )
            ) * 1000
            # Recompute cleanly
            if session.started_at:
                session.wall_duration_ms = (
                    datetime.now(UTC) - session.started_at
                ).total_seconds() * 1000

            report = self._reporter.generate(session)
            session.report = report

            session.finish_stage(
                stage,
                success=True,
                summary=f"Report generated. Final status: {report.final_status}.",
                final_status=report.final_status,
            )
        except Exception as exc:
            session.finish_stage(
                stage,
                success=False,
                error=str(exc),
                summary="Report generation failed.",
            )
            logger.warning(
                "engineering: report generation failed (non-fatal)", error=str(exc)
            )

        # ── Phase 8: Memory persistence ───────────────────────────────────────
        if self._memory_manager is not None:
            try:
                await self._persist_to_memory(session)
            except Exception as exc:
                logger.warning(
                    "engineering: memory persistence failed (non-fatal)",
                    session_id=session.session_id,
                    error=str(exc),
                )

        # ── Finalise ──────────────────────────────────────────────────────────
        session.status = EngineeringStatus.COMPLETED
        session.completed_at = datetime.now(UTC)
        if session.started_at:
            session.wall_duration_ms = (
                session.completed_at - session.started_at
            ).total_seconds() * 1000
        self._successful_sessions += 1

        logger.info(
            "engineering session completed",
            session_id=session.session_id,
            final_status=session.report.final_status if session.report else "UNKNOWN",
            duration_ms=round(session.wall_duration_ms, 1),
        )

    # ── Memory persistence ────────────────────────────────────────────────────

    async def _persist_to_memory(self, session: EngineeringSession) -> None:
        """Store session outcomes in the MemoryManager."""
        if self._memory_manager is None:
            return

        # Store the session summary
        final_status = (
            session.report.final_status if session.report else session.status.name
        )
        category = (
            session.interpretation.category.value
            if session.interpretation
            else "unknown"
        )
        complexity = (
            session.interpretation.complexity.value
            if session.interpretation
            else "unknown"
        )

        summary = (
            f"Engineering session {session.session_id[:8]}: [{category}/{complexity}] "
            f"Goal='{session.goal[:100]}' "
            f"Status={final_status} "
            f"Duration={session.wall_duration_ms / 1000:.1f}s "
            f"Tasks completed={len(session.completed_tasks)} "
            f"failed={len(session.failed_tasks)}"
        )

        await self._memory_manager.set(
            key=f"engineering_session:{session.session_id}",
            content=summary,
            namespace=_MEMORY_NAMESPACE,
            session_id=session.session_id,
            goal=session.goal[:200],
            category=category,
            complexity=complexity,
            final_status=final_status,
        )

        # Store successful strategy if session passed
        if final_status == "PASSED":
            strategy_key = f"strategy:{category}:{session.session_id[:8]}"
            strategy_content = (
                f"Successful {category} strategy for: '{session.goal[:100]}'. "
                f"Approach: {session.interpretation.complexity.value} complexity, "
                f"{len(session.interpretation.required_agents)} agents used."
                if session.interpretation
                else summary
            )
            await self._memory_manager.set(
                key=strategy_key,
                content=strategy_content,
                namespace=_MEMORY_NAMESPACE,
                category=category,
                session_id=session.session_id,
            )

        # Store validation history
        if session.validation_result:
            vr = session.validation_result
            await self._memory_manager.set(
                key=f"validation:{session.session_id}",
                content=(
                    f"Validation for session {session.session_id[:8]}: "
                    f"{'PASSED' if vr.is_passing else 'FAILED'} "
                    f"({vr.passed_checks}/{vr.total_checks} checks). {vr.summary}"
                ),
                namespace=_MEMORY_NAMESPACE,
                session_id=session.session_id,
                is_passing=vr.is_passing,
            )

        logger.debug(
            "engineering: session persisted to memory",
            session_id=session.session_id,
            namespace=_MEMORY_NAMESPACE,
        )
