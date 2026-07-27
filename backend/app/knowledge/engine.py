"""KnowledgeEngine — top-level facade + planner and repository integration hooks.

Wraps KnowledgeMemoryManager and exposes async methods for the API layer.
Handles all asyncio.to_thread bridging so callers never block the event loop.

Planner integration
-------------------
``retrieve_for_planning(goal)`` returns a list of relevant memories that
the MemoryAwarePlanner injects into the planner context before calling
async_plan().  Call this BEFORE creating a plan.

``store_task(goal, plan, result)`` persists a completed task execution
as a TASK-type memory.

Repository integration
----------------------
``store_repository_analysis(record)`` converts a completed RepositoryAnalyzer
result dict into a REPOSITORY-type memory and stores it.

A hook can be registered with RepositoryAnalyzer via
``register_completion_hook`` so it fires automatically on COMPLETED analyses.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from app.core.logging import get_logger
from app.knowledge.manager import KnowledgeMemoryManager
from app.knowledge.store import MemoryRecord, MemoryStore, MemoryType

logger = get_logger(__name__)

# Module-level singleton store — replaced in tests
_DEFAULT_DB_PATH = "/tmp/lish_os_memory.db"


class KnowledgeEngine:
    """Async facade over KnowledgeMemoryManager.

    Args:
        db_path: Path to the SQLite database.  Defaults to a file in /tmp.
                 Use ``:memory:`` for tests.
        manager: Inject a pre-built manager (for testing / DI).
    """

    def __init__(
        self,
        db_path: str | None = None,
        manager: KnowledgeMemoryManager | None = None,
    ) -> None:
        if manager is not None:
            self._mgr = manager
        else:
            store = MemoryStore(db_path or _DEFAULT_DB_PATH)
            self._mgr = KnowledgeMemoryManager(store=store)

    # ── Async public API ──────────────────────────────────────────────────────

    async def store(self, record: MemoryRecord) -> MemoryRecord:
        """Persist a memory record asynchronously."""
        return await asyncio.to_thread(self._mgr.store, record)

    async def get(self, memory_id: str) -> MemoryRecord | None:
        return await asyncio.to_thread(self._mgr.get, memory_id)

    async def delete(self, memory_id: str) -> bool:
        return await asyncio.to_thread(self._mgr.delete, memory_id)

    async def search(
        self,
        query: str,
        *,
        repository_id: str | None = None,
        limit: int = 10,
        min_score: float = 0.0,
        memory_type: str | None = None,
    ) -> list[tuple[MemoryRecord, float]]:
        """Search memories. Returns (record, score) pairs ranked best-first."""
        return await asyncio.to_thread(
            self._mgr.search,
            query,
            repository_id=repository_id,
            limit=limit,
            min_score=min_score,
            memory_type=memory_type,
        )

    async def repository_memories(
        self, repository_id: str, *, limit: int = 50
    ) -> list[MemoryRecord]:
        return await asyncio.to_thread(
            self._mgr.repository_memories, repository_id, limit=limit
        )

    async def recent(self, *, limit: int = 20) -> list[MemoryRecord]:
        return await asyncio.to_thread(self._mgr.recent, limit=limit)

    async def list_all(
        self,
        *,
        memory_type: MemoryType | str | None = None,
        repository_id: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[MemoryRecord]:
        return await asyncio.to_thread(
            self._mgr.list_all,
            memory_type=memory_type,
            repository_id=repository_id,
            limit=limit,
            offset=offset,
        )

    async def consolidate(
        self,
        *,
        max_age_days: int = 90,
        min_importance: float = 0.3,
    ) -> dict[str, int]:
        return await asyncio.to_thread(
            self._mgr.consolidate,
            max_age_days=max_age_days,
            min_importance=min_importance,
        )

    async def count(self, *, memory_type: MemoryType | str | None = None) -> int:
        return await asyncio.to_thread(self._mgr.count, memory_type=memory_type)

    # ── Planner integration ───────────────────────────────────────────────────

    async def retrieve_for_planning(
        self,
        goal: str,
        *,
        repository_id: str | None = None,
        limit: int = 5,
    ) -> list[MemoryRecord]:
        """Return relevant memories to inject into planner context.

        Called BEFORE TaskPlanner.async_plan() so recent/relevant context
        can be appended to the prompt.

        Args:
            goal:          The user goal string.
            repository_id: Optionally restrict to a specific repository.
            limit:         Maximum memories to return.

        Returns:
            List of MemoryRecord sorted by relevance × importance × recency.
        """
        results = await self.search(
            goal,
            repository_id=repository_id,
            limit=limit,
            min_score=0.01,
        )
        return [r for r, _ in results]

    async def store_task_memory(
        self,
        goal: str,
        plan_id: str,
        result_output: str,
        *,
        status: str = "COMPLETED",
        repository_id: str = "",
        tags: list[str] | None = None,
        importance_score: float = 0.6,
    ) -> MemoryRecord:
        """Store a completed task execution as TASK-type memory.

        Args:
            goal:             The user's original goal.
            plan_id:          ExecutionPlan UUID.
            result_output:    Aggregated result text.
            status:           "COMPLETED" or "FAILED".
            repository_id:    Optional repository context.
            tags:             Additional tags.
            importance_score: Default 0.6 (higher if succeeded).
        """
        if status == "COMPLETED":
            importance_score = max(importance_score, 0.6)
            tags = (tags or []) + ["completed", "task"]
        else:
            importance_score = min(importance_score, 0.4)
            tags = (tags or []) + ["failed", "task", "error"]

        record = MemoryRecord(
            type             = MemoryType.TASK,
            title            = f"Task: {goal[:80]}",
            summary          = f"{status} — {goal[:200]}",
            content          = result_output[:4000],
            importance_score = importance_score,
            tags             = tags or [],
            source           = "task_api",
            repository_id    = repository_id,
            metadata         = {"plan_id": plan_id, "status": status},
        )
        return await self.store(record)

    async def store_conversation(
        self,
        session_id: str,
        user_message: str,
        assistant_response: str,
        *,
        repository_id: str = "",
        importance_score: float = 0.4,
    ) -> MemoryRecord:
        """Store a conversation exchange as CONVERSATION-type memory."""
        record = MemoryRecord(
            type             = MemoryType.CONVERSATION,
            title            = f"Conversation: {user_message[:60]}",
            summary          = user_message[:200],
            content          = f"User: {user_message}\n\nAssistant: {assistant_response}",
            importance_score = importance_score,
            tags             = ["conversation", "chat"],
            source           = "chat_api",
            repository_id    = repository_id,
            metadata         = {"session_id": session_id},
        )
        return await self.store(record)

    async def store_decision(
        self,
        title: str,
        rationale: str,
        outcome: str,
        *,
        repository_id: str = "",
        tags: list[str] | None = None,
        importance_score: float = 0.8,
    ) -> MemoryRecord:
        """Store an important decision and its rationale."""
        record = MemoryRecord(
            type             = MemoryType.DECISION,
            title            = title[:120],
            summary          = rationale[:300],
            content          = f"Rationale: {rationale}\n\nOutcome: {outcome}",
            importance_score = importance_score,
            tags             = (tags or []) + ["decision"],
            source           = "manual",
            repository_id    = repository_id,
        )
        return await self.store(record)

    async def store_error(
        self,
        error_message: str,
        fix: str,
        *,
        repository_id: str = "",
        tags: list[str] | None = None,
    ) -> MemoryRecord:
        """Store an error and its successful fix."""
        record = MemoryRecord(
            type             = MemoryType.ERROR,
            title            = f"Error: {error_message[:80]}",
            summary          = error_message[:300],
            content          = f"Error: {error_message}\n\nFix: {fix}",
            importance_score = 0.7,
            tags             = (tags or []) + ["error", "fix"],
            source           = "system",
            repository_id    = repository_id,
        )
        return await self.store(record)

    async def store_tool_usage(
        self,
        tool_name: str,
        input_summary: str,
        output_summary: str,
        *,
        success: bool = True,
        repository_id: str = "",
    ) -> MemoryRecord:
        """Store a tool invocation outcome."""
        record = MemoryRecord(
            type             = MemoryType.TOOL_USAGE,
            title            = f"Tool: {tool_name}",
            summary          = input_summary[:200],
            content          = f"Tool: {tool_name}\nInput: {input_summary}\nOutput: {output_summary}",
            importance_score = 0.5 if success else 0.6,
            tags             = ["tool", tool_name.lower(), "success" if success else "failure"],
            source           = "tool_manager",
            repository_id    = repository_id,
            metadata         = {"tool_name": tool_name, "success": success},
        )
        return await self.store(record)

    # ── Repository integration ────────────────────────────────────────────────

    async def store_repository_analysis(
        self,
        analysis: dict[str, Any],
    ) -> MemoryRecord:
        """Convert a completed RepositoryAnalyzer result into REPOSITORY memory.

        This is called automatically by the completion hook registered via
        ``register_with_repository_analyzer()``.

        Args:
            analysis: The full analysis dict from RepositoryAnalyzer._run().

        Returns:
            The saved MemoryRecord.
        """
        repo_name   = analysis.get("project_name", "unknown")
        repo_path   = analysis.get("path", "")
        analysis_id = analysis.get("analysis_id", "")
        languages   = [l.get("name") if isinstance(l, dict) else l
                       for l in analysis.get("languages", [])]
        frameworks  = [f.get("name") if isinstance(f, dict) else f
                       for f in analysis.get("frameworks", [])]
        databases   = [d.get("name") if isinstance(d, dict) else d
                       for d in analysis.get("databases", [])]
        arch_layers = [a.get("name") if isinstance(a, dict) else a
                       for a in analysis.get("architecture_layers", [])]
        health      = analysis.get("health_score", 0)
        ptype       = analysis.get("project_type", "unknown")
        routes      = len(analysis.get("api_routes", []))
        total_files = analysis.get("total_files", 0)

        summary = (
            f"{repo_name} ({ptype}) — "
            f"{', '.join(str(l) for l in languages[:3]) or 'unknown'} — "
            f"Health {health}/100 — "
            f"{total_files} files"
        )

        content_parts = [
            f"Repository: {repo_name}",
            f"Path: {repo_path}",
            f"Type: {ptype}",
            f"Languages: {', '.join(str(l) for l in languages)}",
            f"Frameworks: {', '.join(str(f) for f in frameworks)}",
            f"Databases: {', '.join(str(d) for d in databases)}",
            f"Architecture: {', '.join(str(a) for a in arch_layers)}",
            f"API Routes: {routes}",
            f"Files: {total_files}",
            f"Health Score: {health}/100",
        ]
        # Append risks
        for risk in analysis.get("risks", [])[:5]:
            msg = risk.get("message") if isinstance(risk, dict) else str(risk)
            content_parts.append(f"Risk: {msg}")

        tags = (
            ["repository", ptype]
            + [str(l).lower() for l in languages[:3]]
            + [str(f).lower() for f in frameworks[:3]]
        )

        record = MemoryRecord(
            type             = MemoryType.REPOSITORY,
            title            = f"Repository: {repo_name}",
            summary          = summary,
            content          = "\n".join(content_parts),
            importance_score = min(1.0, 0.5 + health / 200.0),
            tags             = tags,
            source           = "repository_analyzer",
            repository_id    = analysis_id,
            metadata         = {
                "analysis_id": analysis_id,
                "health_score": health,
                "total_files": total_files,
                "languages": languages,
                "frameworks": frameworks,
            },
        )
        saved = await self.store(record)
        logger.info(
            "repository analysis stored in memory",
            memory_id=saved.memory_id,
            repo=repo_name,
            health=health,
        )
        return saved

    def register_with_repository_analyzer(self, analyzer: Any) -> None:
        """Register a post-analysis callback with a RepositoryAnalyzer instance.

        The callback fires after every COMPLETED analysis and stores
        the result automatically via ``store_repository_analysis()``.

        Args:
            analyzer: A RepositoryAnalyzer instance.
        """
        original_run = analyzer._run.__func__ if hasattr(analyzer._run, "__func__") else None

        engine = self

        async def _hooked_run(self_inner: Any, **kwargs: Any) -> None:
            await original_run(self_inner, **kwargs) if original_run else None
            record = type(analyzer).get(kwargs.get("analysis_id", ""))
            if record and record.get("status") == "COMPLETED":
                try:
                    await engine.store_repository_analysis(record)
                except Exception as exc:
                    logger.warning(
                        "failed to store repository analysis in memory",
                        error=str(exc),
                    )

        # Simpler approach: patch the instance's _run directly
        import types
        analyzer._run = types.MethodType(
            _make_hooked_run(analyzer._run, engine), analyzer
        )

    # ── Manager access (for tests / API) ─────────────────────────────────────

    @property
    def manager(self) -> KnowledgeMemoryManager:
        return self._mgr


def _make_hooked_run(original_run: Any, engine: "KnowledgeEngine") -> Any:
    """Return a coroutine function that calls original_run then stores result."""
    import functools

    @functools.wraps(original_run)
    async def hooked(self_inner: Any, **kwargs: Any) -> None:
        await original_run(**kwargs)
        analysis_id = kwargs.get("analysis_id", "")
        if analysis_id:
            from app.repository.analyzer import _ANALYSES
            record = _ANALYSES.get(analysis_id)
            if record and record.get("status") == "COMPLETED":
                try:
                    await engine.store_repository_analysis(record)
                except Exception as exc:
                    logger.warning(
                        "repo memory hook failed", error=str(exc)
                    )

    return hooked


# ── Planner integration wrapper ───────────────────────────────────────────────

class MemoryAwarePlanner:
    """Wraps TaskPlanner.async_plan() with memory retrieval.

    Retrieves relevant memories BEFORE planning and injects them into the
    planner's goal prompt as additional context.  Does NOT modify planner.py.

    Args:
        planner:        A TaskPlanner instance.
        engine:         A KnowledgeEngine instance.
        max_memories:   Maximum memories to inject. Default 3.
        inject_prefix:  Text prepended to goal when memories are found.
    """

    def __init__(
        self,
        planner: Any,
        engine: "KnowledgeEngine",
        max_memories: int = 3,
    ) -> None:
        self._planner      = planner
        self._engine       = engine
        self._max_memories = max_memories

    async def async_plan(self, goal: str, *, repository_id: str | None = None) -> Any:
        """Plan with memory context injected.

        Args:
            goal:          The user goal.
            repository_id: Optionally scope memory retrieval to a repository.

        Returns:
            An ExecutionPlan (same as TaskPlanner.async_plan).
        """
        memories = await self._engine.retrieve_for_planning(
            goal,
            repository_id=repository_id,
            limit=self._max_memories,
        )

        enriched_goal = goal
        if memories:
            context_parts = ["Relevant context from previous work:"]
            for i, mem in enumerate(memories, 1):
                context_parts.append(f"{i}. [{mem.type.value}] {mem.title}: {mem.summary[:150]}")
            context_block = "\n".join(context_parts)
            enriched_goal = f"{context_block}\n\nCurrent goal: {goal}"
            logger.debug(
                "memory context injected into planner",
                goal=goal[:60],
                memories_injected=len(memories),
            )

        return await self._planner.async_plan(enriched_goal)

    def plan(self, goal: str) -> Any:
        """Synchronous plan (no memory injection — use async_plan for full integration)."""
        return self._planner.plan(goal)
