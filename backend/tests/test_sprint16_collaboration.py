"""Sprint 16 — Multi-Agent Collaboration Engine tests.

Coverage
--------
SharedWorkspace
  - publish creates entry with correct fields
  - read returns entry or None
  - publish raises WorkspaceConflict on duplicate key (different worker)
  - publish with allow_update increments revision
  - same worker can republish without conflict
  - claim_resource grants and denies correctly
  - release_resource removes claim
  - resource_owner returns current holder
  - post_progress appends to progress_notes
  - activity_log records all actions in order
  - snapshot returns complete dict
  - read_all returns snapshot
  - keys() lists all keys

DependencyResolver
  - compute_waves: single task → one wave
  - compute_waves: linear chain → sequential waves
  - compute_waves: independent tasks → single parallel wave
  - compute_waves: diamond dependency → correct wave order
  - compute_waves: cycle raises DependencyCycleError
  - topological_order: preserves dependency ordering
  - ready_tasks: returns tasks with satisfied deps
  - critical_path: single task → length 1
  - critical_path: linear chain → full chain
  - critical_path: empty input → length 0
  - validate: detects self-reference
  - validate: accepts external dependencies silently
  - dependency_nodes: correct depth assignment

ConflictResolver
  - detect: no conflicts on clean tasks
  - detect: duplicate work flagged
  - detect: conflicting conclusions flagged (secure vs vulnerable)
  - detect: edit conflicts from workspace revision > 1
  - resolve: AUTO_RESOLVED sets resolved=True
  - resolve: MERGED sets resolved=True
  - resolve: ESCALATED stays resolved=False
  - ConflictReport aggregation counts
  - ConflictReport.to_dict() shape

ResultMerger
  - merge: all success → narrative has all sections
  - merge: failed tasks → failure section in narrative
  - merge: skipped tasks → no output in narrative
  - merge: duplicate sentences removed
  - merge: provenance preserved in sections
  - merge: is_successful True only when all succeed
  - merge: wall_duration_ms forwarded
  - MergedResult.to_dict() shape

TaskCoordinator
  - coordinate: empty task list → zero results
  - coordinate: single task → runs and publishes to workspace
  - coordinate: two independent tasks → both run (parallel)
  - coordinate: two sequential tasks (dependency) → correct order
  - coordinate: failed employee → task marked FAILED
  - coordinate: workspace receives published output after success

CollaborationManager
  - start: creates session, runs pipeline end-to-end (mocked planner+manager)
  - start: session status COMPLETED after success
  - start: session error captured on failure
  - get_session: returns session by id
  - get_session: None for unknown id
  - list_sessions: returns all sessions
  - health(): returns dict with expected keys

API endpoints (with mocked CollaborationManager)
  - POST /collaboration/start → 202 with collaboration_id
  - GET  /collaboration/{id} → 200 session status
  - GET  /collaboration/{id} → 404 for unknown id
  - GET  /collaboration/{id}/timeline → 200 events list
  - GET  /collaboration/{id}/results → 200 merged result when COMPLETED
  - GET  /collaboration/{id}/results → 409 when still RUNNING
  - GET  /collaboration/{id}/workspace → 200 workspace snapshot
  - GET  /collaboration → 200 list of sessions
  - POST /collaboration/start → 503 when kernel not initialized

Planner integration
  - CollaborationManager._plan_to_collab_tasks maps all fields correctly
  - workspace_key is a slug derived from task title

Memory integration
  - _persist_to_memory calls memory_manager.store with correct args

Regression
  - All existing imports from collaboration module work
  - CollaborationManager does not affect TaskPlanner.plan()
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from app.collaboration.collaboration_manager import (
    CollaborationManager,
    CollaborationSession,
    CollaborationStatus,
)
from app.collaboration.conflict_resolver import (
    Conflict,
    ConflictReport,
    ConflictResolver,
    ConflictType,
    ResolutionStrategy,
)
from app.collaboration.dependency_resolver import (
    DependencyCycleError,
    DependencyResolver,
)
from app.collaboration.result_merger import (
    ResultMerger,
)
from app.collaboration.shared_workspace import (
    SharedWorkspace,
    WorkspaceConflict,
)
from app.collaboration.task_coordinator import (
    CollaborationTask,
    CollaborationTaskStatus,
    CoordinationResult,
    TaskCoordinator,
    WorkerInfo,
)
from app.main import app


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


# ═══════════════════════════════════════════════════════════════════════════════
# Helpers
# ═══════════════════════════════════════════════════════════════════════════════


def _make_collab_task(
    title: str = "Do work",
    employee_type: str = "developer",
    dependencies: list[str] | None = None,
    workspace_key: str = "",
) -> CollaborationTask:
    return CollaborationTask(
        title=title,
        description=f"Description for: {title}",
        employee_type=employee_type,
        dependencies=dependencies or [],
        workspace_key=workspace_key or title.lower().replace(" ", "_"),
    )


def _make_task_result(success: bool = True, output: str = "Done.") -> MagicMock:
    r = MagicMock()
    r.success = success
    r.output = output if success else ""
    r.error = None if success else "Task failed"
    r.duration_ms = 123.0
    return r


def _make_employee_mock(success: bool = True, output: str = "Result") -> MagicMock:
    emp = MagicMock()
    emp.config = MagicMock()
    emp.config.id = str(uuid.uuid4())
    emp.run = AsyncMock(return_value=_make_task_result(success=success, output=output))
    return emp


def _make_employee_manager(success: bool = True, output: str = "Result") -> MagicMock:
    emp = _make_employee_mock(success=success, output=output)
    mgr = MagicMock()
    mgr.start_employee = AsyncMock(return_value=emp)
    mgr.stop_employee = AsyncMock()
    return mgr


def _make_execution_plan(n: int = 2, chain: bool = False) -> MagicMock:
    """Build a mock ExecutionPlan with n tasks, optionally chained."""
    tasks = []
    for i in range(n):
        t = MagicMock()
        t.id = str(uuid.uuid4())
        t.title = f"Task {i + 1}"
        t.description = f"Description {i + 1}"
        t.assigned_employee = ["researcher", "developer", "ceo"][i % 3]
        t.dependencies = [tasks[i - 1].id] if (chain and i > 0) else []
        t.priority = MagicMock()
        t.priority.value = 5
        t.status = MagicMock()
        t.status.name = "PENDING"
        t.estimated_duration = 30
        tasks.append(t)
    plan = MagicMock()
    plan.id = str(uuid.uuid4())
    plan.goal = "Test goal"
    plan.category = "research"
    plan.tasks = tasks
    return plan


def _make_planner(n: int = 2, chain: bool = False) -> MagicMock:
    plan = _make_execution_plan(n=n, chain=chain)
    planner = MagicMock()
    planner.async_plan = AsyncMock(return_value=plan)
    planner.plan = MagicMock(return_value=plan)
    return planner


# ═══════════════════════════════════════════════════════════════════════════════
# SharedWorkspace
# ═══════════════════════════════════════════════════════════════════════════════


@pytest.mark.anyio
async def test_workspace_publish_creates_entry() -> None:
    ws = SharedWorkspace("collab-1")
    entry = await ws.publish("key1", "worker-1", "developer", "hello world")
    assert entry.key == "key1"
    assert entry.worker_id == "worker-1"
    assert entry.worker_type == "developer"
    assert entry.content == "hello world"
    assert entry.revision == 1


@pytest.mark.anyio
async def test_workspace_read_returns_entry() -> None:
    ws = SharedWorkspace("collab-1")
    await ws.publish("key1", "w1", "researcher", "content")
    entry = await ws.read("key1")
    assert entry is not None
    assert entry.content == "content"


@pytest.mark.anyio
async def test_workspace_read_none_for_missing_key() -> None:
    ws = SharedWorkspace("collab-1")
    entry = await ws.read("nonexistent")
    assert entry is None


@pytest.mark.anyio
async def test_workspace_conflict_on_duplicate_key_different_worker() -> None:
    ws = SharedWorkspace("collab-1")
    await ws.publish("key1", "worker-A", "developer", "output A")
    with pytest.raises(WorkspaceConflict) as exc_info:
        await ws.publish("key1", "worker-B", "researcher", "output B")
    assert exc_info.value.key == "key1"
    assert exc_info.value.existing_worker == "worker-A"
    assert exc_info.value.new_worker == "worker-B"


@pytest.mark.anyio
async def test_workspace_allow_update_increments_revision() -> None:
    ws = SharedWorkspace("collab-1")
    await ws.publish("key1", "worker-A", "developer", "v1")
    entry = await ws.publish("key1", "worker-B", "researcher", "v2", allow_update=True)
    assert entry.revision == 2
    assert entry.content == "v2"


@pytest.mark.anyio
async def test_workspace_same_worker_can_republish_without_conflict() -> None:
    ws = SharedWorkspace("collab-1")
    await ws.publish("key1", "worker-A", "developer", "v1")
    # Same worker, no allow_update — should not raise (same worker_id)
    entry = await ws.publish("key1", "worker-A", "developer", "v2")
    assert entry.content == "v2"


@pytest.mark.anyio
async def test_workspace_claim_and_deny() -> None:
    ws = SharedWorkspace("collab-1")
    granted = await ws.claim_resource("codebase", "worker-A")
    assert granted is True
    denied = await ws.claim_resource("codebase", "worker-B")
    assert denied is False


@pytest.mark.anyio
async def test_workspace_claim_same_worker_again() -> None:
    ws = SharedWorkspace("collab-1")
    await ws.claim_resource("docs", "worker-A")
    # Same worker can reclaim
    result = await ws.claim_resource("docs", "worker-A")
    assert result is True


@pytest.mark.anyio
async def test_workspace_release_resource() -> None:
    ws = SharedWorkspace("collab-1")
    await ws.claim_resource("docs", "worker-A")
    await ws.release_resource("docs", "worker-A")
    owner = await ws.resource_owner("docs")
    assert owner is None


@pytest.mark.anyio
async def test_workspace_resource_owner() -> None:
    ws = SharedWorkspace("collab-1")
    assert await ws.resource_owner("x") is None
    await ws.claim_resource("x", "w1")
    assert await ws.resource_owner("x") == "w1"


@pytest.mark.anyio
async def test_workspace_post_progress() -> None:
    ws = SharedWorkspace("collab-1")
    await ws.post_progress("w1", "developer", "Starting analysis", pct_done=10.0)
    notes = await ws.progress_notes()
    assert len(notes) == 1
    assert notes[0].message == "Starting analysis"
    assert notes[0].pct_done == 10.0


@pytest.mark.anyio
async def test_workspace_activity_log_order() -> None:
    ws = SharedWorkspace("collab-1")
    await ws.publish("k1", "w1", "developer", "out1")
    await ws.claim_resource("res1", "w1")
    await ws.post_progress("w1", "developer", "50% done")
    log = await ws.activity_log()
    actions = [a.action for a in log]
    assert actions == ["publish", "claim", "progress"]


@pytest.mark.anyio
async def test_workspace_snapshot_shape() -> None:
    ws = SharedWorkspace("collab-42")
    await ws.publish("k1", "w1", "researcher", "data")
    snap = await ws.snapshot()
    assert snap["collaboration_id"] == "collab-42"
    assert "k1" in snap["entries"]
    assert isinstance(snap["activity"], list)


@pytest.mark.anyio
async def test_workspace_read_all_returns_dict() -> None:
    ws = SharedWorkspace("c1")
    await ws.publish("a", "w1", "ceo", "A")
    await ws.publish("b", "w2", "designer", "B")
    all_entries = await ws.read_all()
    assert set(all_entries.keys()) == {"a", "b"}


@pytest.mark.anyio
async def test_workspace_keys_listing() -> None:
    ws = SharedWorkspace("c1")
    await ws.publish("x", "w1", "developer", "X")
    await ws.publish("y", "w2", "researcher", "Y")
    keys = await ws.keys()
    assert sorted(keys) == ["x", "y"]


# ═══════════════════════════════════════════════════════════════════════════════
# DependencyResolver
# ═══════════════════════════════════════════════════════════════════════════════


def _dep_task(task_id: str, deps: list[str] | None = None) -> MagicMock:
    t = MagicMock()
    t.id = task_id
    t.dependencies = deps or []
    return t


def test_dependency_resolver_single_task() -> None:
    resolver = DependencyResolver()
    tasks = [_dep_task("t1")]
    waves = resolver.compute_waves(tasks)
    assert len(waves) == 1
    assert waves[0].task_ids == ["t1"]
    assert waves[0].wave_index == 0


def test_dependency_resolver_linear_chain() -> None:
    resolver = DependencyResolver()
    tasks = [
        _dep_task("t1"),
        _dep_task("t2", ["t1"]),
        _dep_task("t3", ["t2"]),
    ]
    waves = resolver.compute_waves(tasks)
    assert len(waves) == 3
    assert "t1" in waves[0].task_ids
    assert "t2" in waves[1].task_ids
    assert "t3" in waves[2].task_ids


def test_dependency_resolver_parallel_tasks() -> None:
    resolver = DependencyResolver()
    tasks = [_dep_task("t1"), _dep_task("t2"), _dep_task("t3")]
    waves = resolver.compute_waves(tasks)
    assert len(waves) == 1
    assert sorted(waves[0].task_ids) == ["t1", "t2", "t3"]


def test_dependency_resolver_diamond() -> None:
    resolver = DependencyResolver()
    tasks = [
        _dep_task("root"),
        _dep_task("left", ["root"]),
        _dep_task("right", ["root"]),
        _dep_task("merge", ["left", "right"]),
    ]
    waves = resolver.compute_waves(tasks)
    wave_map = {tid: w.wave_index for w in waves for tid in w.task_ids}
    assert wave_map["root"] < wave_map["left"]
    assert wave_map["root"] < wave_map["right"]
    assert wave_map["left"] < wave_map["merge"]
    assert wave_map["right"] < wave_map["merge"]


def test_dependency_resolver_cycle_raises() -> None:
    resolver = DependencyResolver()
    tasks = [
        _dep_task("t1", ["t2"]),
        _dep_task("t2", ["t1"]),
    ]
    with pytest.raises(DependencyCycleError) as exc_info:
        resolver.compute_waves(tasks)
    assert "t1" in exc_info.value.cycle_nodes or "t2" in exc_info.value.cycle_nodes


def test_dependency_resolver_topological_order() -> None:
    resolver = DependencyResolver()
    tasks = [_dep_task("t1"), _dep_task("t2", ["t1"]), _dep_task("t3", ["t2"])]
    order = resolver.topological_order(tasks)
    assert order.index("t1") < order.index("t2")
    assert order.index("t2") < order.index("t3")


def test_dependency_resolver_ready_tasks() -> None:
    resolver = DependencyResolver()
    tasks = [_dep_task("t1"), _dep_task("t2", ["t1"]), _dep_task("t3")]
    ready = resolver.ready_tasks(tasks, completed_ids=set())
    ready_ids = {t.id for t in ready}
    assert "t1" in ready_ids
    assert "t3" in ready_ids
    assert "t2" not in ready_ids


def test_dependency_resolver_ready_tasks_after_completion() -> None:
    resolver = DependencyResolver()
    tasks = [_dep_task("t1"), _dep_task("t2", ["t1"])]
    ready = resolver.ready_tasks(tasks, completed_ids={"t1"})
    ready_ids = {t.id for t in ready}
    assert "t2" in ready_ids


def test_dependency_resolver_critical_path_single() -> None:
    resolver = DependencyResolver()
    path = resolver.critical_path([_dep_task("t1")])
    assert path.length == 1
    assert path.task_ids == ["t1"]


def test_dependency_resolver_critical_path_chain() -> None:
    resolver = DependencyResolver()
    tasks = [_dep_task("t1"), _dep_task("t2", ["t1"]), _dep_task("t3", ["t2"])]
    path = resolver.critical_path(tasks)
    assert path.length == 3
    assert path.task_ids == ["t1", "t2", "t3"]


def test_dependency_resolver_critical_path_empty() -> None:
    resolver = DependencyResolver()
    path = resolver.critical_path([])
    assert path.length == 0


def test_dependency_resolver_validate_self_reference() -> None:
    resolver = DependencyResolver()
    tasks = [_dep_task("t1", ["t1"])]
    errors = resolver.validate(tasks)
    assert any("itself" in e for e in errors)


def test_dependency_resolver_validate_external_deps_silent() -> None:
    resolver = DependencyResolver()
    tasks = [_dep_task("t1", ["external-completed-task"])]
    errors = resolver.validate(tasks)
    assert errors == []


def test_dependency_resolver_dependency_nodes_depth() -> None:
    resolver = DependencyResolver()
    tasks = [_dep_task("t1"), _dep_task("t2", ["t1"])]
    nodes = resolver.dependency_nodes(tasks)
    depth_map = {n.task_id: n.depth for n in nodes}
    assert depth_map["t1"] == 0
    assert depth_map["t2"] == 1


def test_dependency_resolver_empty_input() -> None:
    resolver = DependencyResolver()
    waves = resolver.compute_waves([])
    assert waves == []


# ═══════════════════════════════════════════════════════════════════════════════
# ConflictResolver
# ═══════════════════════════════════════════════════════════════════════════════


def _conflict_task(
    task_id: str | None = None,
    title: str = "Do work",
    output: str = "",
    worker_id: str | None = None,
    claimed_resources: list[str] | None = None,
) -> MagicMock:
    t = MagicMock()
    t.id = task_id or str(uuid.uuid4())
    t.title = title
    t.output = output
    t.worker_id = worker_id or str(uuid.uuid4())
    t.claimed_resources = claimed_resources or []
    return t


def test_conflict_resolver_no_conflicts_clean_tasks() -> None:
    resolver = ConflictResolver()
    tasks = [
        _conflict_task(title="Research competitors", output="Found 5 competitors."),
        _conflict_task(title="Write documentation", output="Docs are complete."),
    ]
    report = resolver.detect("collab-1", tasks, {}, {})
    assert report.total == 0


def test_conflict_resolver_duplicate_work_detected() -> None:
    resolver = ConflictResolver()
    tasks = [
        _conflict_task(title="Write docs"),
        _conflict_task(title="Write docs"),
    ]
    report = resolver.detect("collab-1", tasks, {}, {})
    dupes = [
        c for c in report.conflicts if c.conflict_type == ConflictType.DUPLICATE_WORK
    ]
    assert len(dupes) == 1


def test_conflict_resolver_conflicting_conclusions_detected() -> None:
    resolver = ConflictResolver()
    tasks = [
        _conflict_task(title="Security audit", output="The system is secure and safe."),
        _conflict_task(
            title="Pen test", output="Found a critical vulnerability and risk."
        ),
    ]
    report = resolver.detect("collab-1", tasks, {}, {})
    conclusion_conflicts = [
        c
        for c in report.conflicts
        if c.conflict_type == ConflictType.CONFLICTING_CONCLUSIONS
    ]
    assert len(conclusion_conflicts) >= 1


def test_conflict_resolver_edit_conflicts_from_revision() -> None:
    resolver = ConflictResolver()
    # Simulate a workspace entry with revision > 1
    entry = MagicMock()
    entry.revision = 3
    entry.worker_id = "worker-A"
    report = resolver.detect("collab-1", [], {"shared_doc": entry}, {})
    edit_conflicts = [
        c for c in report.conflicts if c.conflict_type == ConflictType.CONFLICTING_EDITS
    ]
    assert len(edit_conflicts) == 1


def test_conflict_resolver_no_edit_conflict_at_revision_one() -> None:
    resolver = ConflictResolver()
    entry = MagicMock()
    entry.revision = 1
    entry.worker_id = "worker-A"
    report = resolver.detect("collab-1", [], {"k": entry}, {})
    edit_conflicts = [
        c for c in report.conflicts if c.conflict_type == ConflictType.CONFLICTING_EDITS
    ]
    assert len(edit_conflicts) == 0


def test_conflict_resolver_resolve_auto_resolved() -> None:
    resolver = ConflictResolver()
    conflict = Conflict(
        conflict_id=str(uuid.uuid4()),
        conflict_type=ConflictType.DUPLICATE_WORK,
        task_ids=["t1", "t2"],
        worker_ids=["w1", "w2"],
        description="Duplicate",
        resolution=ResolutionStrategy.AUTO_RESOLVED,
    )
    report = ConflictReport(collaboration_id="c1", conflicts=[conflict])
    resolver.resolve(report)
    assert report.conflicts[0].resolved is True
    assert report.conflicts[0].resolution_detail != ""


def test_conflict_resolver_resolve_merged() -> None:
    resolver = ConflictResolver()
    conflict = Conflict(
        conflict_id=str(uuid.uuid4()),
        conflict_type=ConflictType.CONFLICTING_CONCLUSIONS,
        task_ids=["t1", "t2"],
        worker_ids=["w1", "w2"],
        description="Contradictory",
        resolution=ResolutionStrategy.MERGED,
    )
    report = ConflictReport(collaboration_id="c1", conflicts=[conflict])
    resolver.resolve(report)
    assert report.conflicts[0].resolved is True


def test_conflict_resolver_resolve_escalated_stays_unresolved() -> None:
    resolver = ConflictResolver()
    conflict = Conflict(
        conflict_id=str(uuid.uuid4()),
        conflict_type=ConflictType.RESOURCE_OWNERSHIP,
        task_ids=["t1"],
        worker_ids=["w1", "w2"],
        description="Resource clash",
        resolution=ResolutionStrategy.ESCALATED_TO_PLANNER,
    )
    report = ConflictReport(collaboration_id="c1", conflicts=[conflict])
    resolver.resolve(report)
    assert report.conflicts[0].resolved is False


def test_conflict_report_counts() -> None:
    resolver = ConflictResolver()
    c1 = Conflict(
        conflict_id="1",
        conflict_type=ConflictType.DUPLICATE_WORK,
        task_ids=[],
        worker_ids=[],
        description="",
        resolution=ResolutionStrategy.AUTO_RESOLVED,
    )
    c2 = Conflict(
        conflict_id="2",
        conflict_type=ConflictType.CONFLICTING_CONCLUSIONS,
        task_ids=[],
        worker_ids=[],
        description="",
        resolution=ResolutionStrategy.MERGED,
    )
    c3 = Conflict(
        conflict_id="3",
        conflict_type=ConflictType.RESOURCE_OWNERSHIP,
        task_ids=[],
        worker_ids=[],
        description="",
        resolution=ResolutionStrategy.ESCALATED_TO_PLANNER,
    )
    report = ConflictReport(collaboration_id="c1", conflicts=[c1, c2, c3])
    assert report.total == 3
    assert report.auto_resolved == 1
    assert report.merged == 1
    assert report.escalated == 1


def test_conflict_report_to_dict_shape() -> None:
    report = ConflictReport(collaboration_id="collab-x", conflicts=[])
    d = report.to_dict()
    assert "collaboration_id" in d
    assert "total" in d
    assert "conflicts" in d
    assert "generated_at" in d


# ═══════════════════════════════════════════════════════════════════════════════
# ResultMerger
# ═══════════════════════════════════════════════════════════════════════════════


def _success_task(title: str, employee: str, output: str) -> CollaborationTask:
    t = _make_collab_task(title=title, employee_type=employee)
    t.status = CollaborationTaskStatus.SUCCESS
    t.output = output
    t.duration_ms = 500.0
    return t


def _failed_task(
    title: str, employee: str, error: str = "Timeout"
) -> CollaborationTask:
    t = _make_collab_task(title=title, employee_type=employee)
    t.status = CollaborationTaskStatus.FAILED
    t.output = ""
    t.error = error
    t.duration_ms = 100.0
    return t


def _skipped_task(title: str, employee: str) -> CollaborationTask:
    t = _make_collab_task(title=title, employee_type=employee)
    t.status = CollaborationTaskStatus.SKIPPED
    t.output = ""
    t.duration_ms = 0.0
    return t


def test_result_merger_all_success_narrative() -> None:
    merger = ResultMerger()
    tasks = [
        _success_task("Research competitors", "researcher", "Found 5 rivals."),
        _success_task("Write docs", "developer", "Documentation complete."),
    ]
    result = merger.merge("c1", "Analyse market", tasks, wall_duration_ms=1000.0)
    assert result.is_successful is True
    assert "Research competitors" in result.narrative
    assert "Write docs" in result.narrative
    assert result.successful_count == 2
    assert result.failed_count == 0


def test_result_merger_failed_task_in_narrative() -> None:
    merger = ResultMerger()
    tasks = [
        _success_task("Research", "researcher", "Done."),
        _failed_task("Deploy", "developer", "Server unreachable"),
    ]
    result = merger.merge("c1", "Ship product", tasks, wall_duration_ms=500.0)
    assert result.is_successful is False
    assert "Server unreachable" in result.narrative or "Deploy" in result.narrative
    assert result.failed_count == 1


def test_result_merger_skipped_no_output_in_narrative() -> None:
    merger = ResultMerger()
    tasks = [_skipped_task("Secret task", "ceo")]
    result = merger.merge("c1", "Goal", tasks)
    assert result.skipped_count == 1
    assert result.successful_count == 0


def test_result_merger_deduplication() -> None:
    merger = ResultMerger()
    repeated = "This sentence appears in both outputs."
    tasks = [
        _success_task("Task A", "researcher", f"{repeated} Unique A content."),
        _success_task("Task B", "developer", f"{repeated} Unique B content."),
    ]
    result = merger.merge("c1", "Goal", tasks)
    assert result.duplicates_removed >= 1


def test_result_merger_provenance_preserved() -> None:
    merger = ResultMerger()
    tasks = [
        _success_task("Research", "researcher", "Finding 1."),
        _success_task("Code", "developer", "Implementation done."),
    ]
    result = merger.merge("c1", "Goal", tasks)
    types = {s.employee_type for s in result.sections}
    assert "researcher" in types
    assert "developer" in types


def test_result_merger_is_successful_false_if_any_fail() -> None:
    merger = ResultMerger()
    tasks = [
        _success_task("Good", "researcher", "OK"),
        _failed_task("Bad", "developer"),
    ]
    result = merger.merge("c1", "Goal", tasks)
    assert result.is_successful is False


def test_result_merger_wall_duration_forwarded() -> None:
    merger = ResultMerger()
    tasks = [_success_task("T", "ceo", "Done.")]
    result = merger.merge("c1", "Goal", tasks, wall_duration_ms=9999.0)
    assert result.wall_duration_ms == 9999.0


def test_merged_result_to_dict_shape() -> None:
    merger = ResultMerger()
    tasks = [_success_task("T", "developer", "Output.")]
    result = merger.merge("c1", "Goal", tasks)
    d = result.to_dict()
    required = [
        "collaboration_id",
        "goal",
        "narrative",
        "sections",
        "is_successful",
        "total_tasks",
        "successful_count",
        "failed_count",
        "skipped_count",
        "duplicates_removed",
        "total_duration_ms",
        "wall_duration_ms",
        "error_summary",
        "merged_at",
    ]
    for key in required:
        assert key in d, f"Missing key in MergedResult.to_dict(): {key}"


def test_result_merger_empty_output_task_skipped_in_narrative() -> None:
    """A success task with empty output should not add a section with empty content."""
    merger = ResultMerger()
    t = _make_collab_task(title="Empty task", employee_type="researcher")
    t.status = CollaborationTaskStatus.SUCCESS
    t.output = ""
    t.duration_ms = 50.0
    result = merger.merge("c1", "Goal", [t])
    # Narrative should note nothing useful was produced
    assert result.narrative != ""


# ═══════════════════════════════════════════════════════════════════════════════
# TaskCoordinator
# ═══════════════════════════════════════════════════════════════════════════════


@pytest.mark.anyio
async def test_coordinator_empty_tasks() -> None:
    ws = SharedWorkspace("c1")
    mgr = _make_employee_manager()
    coord = TaskCoordinator("c1", mgr, ws)
    result = await coord.coordinate([])
    assert result.total == 0
    assert result.is_successful is False  # no tasks = not successful


@pytest.mark.anyio
async def test_coordinator_single_task_success() -> None:
    ws = SharedWorkspace("c1")
    mgr = _make_employee_manager(success=True, output="Great research result.")
    coord = TaskCoordinator("c1", mgr, ws, max_retries=0)
    task = _make_collab_task("Research topic", "researcher")
    result = await coord.coordinate([task])
    assert result.successful == 1
    assert result.failed == 0
    assert task.output == "Great research result."
    assert task.status == CollaborationTaskStatus.SUCCESS


@pytest.mark.anyio
async def test_coordinator_single_task_failure() -> None:
    ws = SharedWorkspace("c1")
    mgr = _make_employee_manager(success=False)
    coord = TaskCoordinator("c1", mgr, ws, max_retries=0)
    task = _make_collab_task("Deploy", "developer")
    result = await coord.coordinate([task])
    assert result.failed == 1
    assert task.status == CollaborationTaskStatus.FAILED


@pytest.mark.anyio
async def test_coordinator_two_independent_tasks_parallel() -> None:
    """Two tasks with no dependencies should both run and succeed."""
    ws = SharedWorkspace("c1")
    mgr = _make_employee_manager(success=True, output="Done.")
    coord = TaskCoordinator("c1", mgr, ws, max_retries=0)
    t1 = _make_collab_task("Task A", "researcher")
    t2 = _make_collab_task("Task B", "developer")
    result = await coord.coordinate([t1, t2])
    assert result.successful == 2
    assert result.failed == 0


@pytest.mark.anyio
async def test_coordinator_sequential_tasks_correct_order() -> None:
    """Task 2 depends on Task 1; workspace context should be passed."""
    ws = SharedWorkspace("c1")
    mgr = _make_employee_manager(success=True, output="Output from worker.")
    coord = TaskCoordinator("c1", mgr, ws, max_retries=0)
    t1 = _make_collab_task("First step", "researcher")
    t2 = _make_collab_task("Second step", "developer", dependencies=[t1.id])
    result = await coord.coordinate([t1, t2])
    assert result.successful == 2
    # t1 must finish before t2 starts
    assert t1.completed_at is not None
    assert t2.started_at is not None


@pytest.mark.anyio
async def test_coordinator_publishes_output_to_workspace() -> None:
    ws = SharedWorkspace("c1")
    mgr = _make_employee_manager(success=True, output="Analysis results.")
    coord = TaskCoordinator("c1", mgr, ws, max_retries=0)
    task = _make_collab_task("Analyse code", "researcher")
    task.workspace_key = "analysis_output"
    await coord.coordinate([task])
    entry = await ws.read("analysis_output")
    assert entry is not None
    assert entry.content == "Analysis results."


@pytest.mark.anyio
async def test_coordinator_timeline_has_events() -> None:
    ws = SharedWorkspace("c1")
    mgr = _make_employee_manager(success=True, output="Done.")
    coord = TaskCoordinator("c1", mgr, ws, max_retries=0)
    task = _make_collab_task("Work", "developer")
    await coord.coordinate([task])
    tl = coord.timeline()
    event_types = {e["event"] for e in tl}
    assert "coordination_started" in event_types
    assert "coordination_completed" in event_types


@pytest.mark.anyio
async def test_coordinator_worker_snapshot_after_run() -> None:
    ws = SharedWorkspace("c1")
    mgr = _make_employee_manager(success=True, output="Done.")
    coord = TaskCoordinator("c1", mgr, ws, max_retries=0)
    task = _make_collab_task("Work", "developer")
    await coord.coordinate([task])
    workers = coord.workers_snapshot()
    assert len(workers) == 1
    assert workers[0].status == "DONE"


@pytest.mark.anyio
async def test_coordinator_dependency_cycle_all_fail() -> None:
    """A cycle in dependencies should mark all tasks as failed."""
    ws = SharedWorkspace("c1")
    mgr = _make_employee_manager()
    coord = TaskCoordinator("c1", mgr, ws, max_retries=0)
    t1 = _make_collab_task("T1", "researcher")
    t2 = _make_collab_task("T2", "developer", dependencies=[t1.id])
    # Artificially create cycle by adding t2 as dep of t1
    t1.dependencies = [t2.id]
    result = await coord.coordinate([t1, t2])
    # All tasks should be failed due to cycle
    assert result.failed == 2


# ═══════════════════════════════════════════════════════════════════════════════
# CollaborationManager
# ═══════════════════════════════════════════════════════════════════════════════


def _make_collaboration_manager(
    n_tasks: int = 2,
    chain: bool = False,
    employee_success: bool = True,
) -> CollaborationManager:
    planner = _make_planner(n=n_tasks, chain=chain)
    emp_mgr = _make_employee_manager(success=employee_success, output="Task output.")
    mgr = CollaborationManager(
        employee_manager=emp_mgr,
        task_planner=planner,
        memory_manager=None,
    )
    return mgr


@pytest.mark.anyio
async def test_collaboration_manager_start_completes() -> None:
    mgr = _make_collaboration_manager(n_tasks=2)
    session = await mgr.start("Analyse repository")
    assert session.status == CollaborationStatus.COMPLETED
    assert session.collaboration_id != ""
    assert session.merged_result is not None
    assert session.conflict_report is not None


@pytest.mark.anyio
async def test_collaboration_manager_start_sets_tasks() -> None:
    mgr = _make_collaboration_manager(n_tasks=3)
    session = await mgr.start("Build a website")
    assert len(session.tasks) == 3


@pytest.mark.anyio
async def test_collaboration_manager_start_with_chain() -> None:
    mgr = _make_collaboration_manager(n_tasks=2, chain=True)
    session = await mgr.start("Deploy API")
    assert session.status == CollaborationStatus.COMPLETED


@pytest.mark.anyio
async def test_collaboration_manager_failed_session_on_planner_error() -> None:
    planner = MagicMock()
    planner.async_plan = AsyncMock(side_effect=RuntimeError("Planning exploded"))
    planner.plan = MagicMock(side_effect=RuntimeError("Planning exploded"))
    emp_mgr = _make_employee_manager()
    mgr = CollaborationManager(emp_mgr, planner)
    session = await mgr.start("Bad goal")
    assert session.status == CollaborationStatus.FAILED
    assert session.error is not None


@pytest.mark.anyio
async def test_collaboration_manager_get_session_returns_session() -> None:
    mgr = _make_collaboration_manager(n_tasks=1)
    session = await mgr.start("Test goal")
    fetched = mgr.get_session(session.collaboration_id)
    assert fetched is session


@pytest.mark.anyio
async def test_collaboration_manager_get_session_unknown_returns_none() -> None:
    mgr = _make_collaboration_manager()
    result = mgr.get_session("nonexistent-id")
    assert result is None


@pytest.mark.anyio
async def test_collaboration_manager_list_sessions() -> None:
    mgr = _make_collaboration_manager(n_tasks=1)
    await mgr.start("Goal A")
    await mgr.start("Goal B")
    sessions = mgr.list_sessions()
    assert len(sessions) == 2


@pytest.mark.anyio
async def test_collaboration_manager_health() -> None:
    mgr = _make_collaboration_manager()
    await mgr.start("Health test")
    health = await mgr.health()
    assert health["status"] == "healthy"
    assert health["total_sessions"] == 1
    assert health["successful_sessions"] == 1
    assert "active_sessions" in health


@pytest.mark.anyio
async def test_collaboration_manager_session_has_timeline() -> None:
    mgr = _make_collaboration_manager(n_tasks=1)
    session = await mgr.start("Test timeline")
    assert len(session.timeline) > 0


@pytest.mark.anyio
async def test_collaboration_manager_session_has_workspace() -> None:
    mgr = _make_collaboration_manager(n_tasks=1)
    session = await mgr.start("Test workspace")
    assert session.workspace is not None


@pytest.mark.anyio
async def test_collaboration_manager_memory_persist_called() -> None:
    memory_mgr = MagicMock()
    memory_mgr.store = AsyncMock()
    planner = _make_planner(n=1)
    emp_mgr = _make_employee_manager(success=True, output="Output.")
    mgr = CollaborationManager(emp_mgr, planner, memory_manager=memory_mgr)
    await mgr.start("Memory test goal")
    memory_mgr.store.assert_called_once()
    call_kwargs = memory_mgr.store.call_args[1]
    assert call_kwargs["memory_type"] == "task"
    assert "collaboration" in call_kwargs["tags"]


def test_collaboration_manager_plan_to_collab_tasks_maps_fields() -> None:
    plan = _make_execution_plan(n=2, chain=True)
    mgr = _make_collaboration_manager()
    tasks = CollaborationManager._plan_to_collab_tasks(plan, "test-collab")
    assert len(tasks) == 2
    assert tasks[0].title == plan.tasks[0].title
    assert tasks[1].dependencies == [plan.tasks[0].id]
    assert tasks[0].employee_type == plan.tasks[0].assigned_employee


def test_collaboration_manager_workspace_key_is_slug() -> None:
    plan = _make_execution_plan(n=1)
    plan.tasks[0].title = "Analyse Repository Structure!"
    mgr = _make_collaboration_manager()
    tasks = CollaborationManager._plan_to_collab_tasks(plan, "c1")
    assert " " not in tasks[0].workspace_key
    assert "!" not in tasks[0].workspace_key


# ═══════════════════════════════════════════════════════════════════════════════
# API endpoints
# ═══════════════════════════════════════════════════════════════════════════════


def _make_mock_session(
    status: str = "COMPLETED",
    goal: str = "Test goal",
    n_tasks: int = 2,
) -> MagicMock:
    """Build a realistic mock CollaborationSession for API tests."""
    from app.collaboration.collaboration_manager import CollaborationStatus as CS

    session = MagicMock(spec=CollaborationSession)
    session.collaboration_id = str(uuid.uuid4())
    session.goal = goal
    session.status = CS[status]
    session.created_at = datetime.now(UTC)
    session.started_at = datetime.now(UTC)
    session.completed_at = datetime.now(UTC)
    session.wall_duration_ms = 1234.5
    session.error = None
    session.timeline = []
    session.is_terminal = status in ("COMPLETED", "FAILED")

    # Tasks
    tasks = []
    for i in range(n_tasks):
        t = MagicMock()
        t.id = str(uuid.uuid4())
        t.title = f"Task {i + 1}"
        t.description = "Do something"
        t.employee_type = "developer"
        t.dependencies = []
        t.workspace_key = f"task_{i}"
        t.priority = 5
        t.status = CollaborationTaskStatus.SUCCESS
        t.worker_id = str(uuid.uuid4())
        t.output = "Output text"
        t.error = None
        t.started_at = datetime.now(UTC)
        t.completed_at = datetime.now(UTC)
        t.duration_ms = 500.0
        tasks.append(t)
    session.tasks = tasks

    # CoordinationResult
    coord = MagicMock()
    coord.successful = n_tasks
    coord.failed = 0
    coord.skipped = 0
    session.coordination_result = coord

    # Workspace
    ws = MagicMock()
    ws.read_all = AsyncMock(return_value={})
    ws.activity_log = AsyncMock(return_value=[])
    ws.progress_notes = AsyncMock(return_value=[])
    ws.all_resource_claims = AsyncMock(return_value={})
    session.workspace = ws

    # ConflictReport
    cr = MagicMock()
    cr.conflicts = []
    cr.to_dict = MagicMock(return_value={"total": 0, "conflicts": []})
    session.conflict_report = cr

    # MergedResult
    mr = MagicMock()
    mr.narrative = "# Test goal\n\n## Task 1 · Developer\nOutput text"
    mr.sections = []
    mr.is_successful = True
    mr.successful_count = n_tasks
    mr.failed_count = 0
    mr.skipped_count = 0
    mr.duplicates_removed = 0
    mr.total_duration_ms = 1000.0
    mr.error_summary = None
    mr.merged_at = datetime.now(UTC)
    session.merged_result = mr

    return session


def _make_mock_manager(
    session: MagicMock | None = None,
    status: str = "COMPLETED",
) -> tuple[MagicMock, MagicMock]:
    mgr = MagicMock()
    s = session or _make_mock_session(status=status)
    mgr.get_session = MagicMock(return_value=s)
    mgr.list_sessions = MagicMock(return_value=[s])
    mgr._sessions = {s.collaboration_id: s}
    mgr._run_session = AsyncMock()
    return mgr, s


@pytest.mark.anyio
async def test_api_start_collaboration_returns_202() -> None:
    mock_mgr, mock_session = _make_mock_manager()
    with patch(
        "app.api.v1.collaboration._get_collaboration_manager", return_value=mock_mgr
    ):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post(
                "/api/v1/collaboration/start",
                json={"goal": "Analyse the repository"},
            )
    assert resp.status_code == 202
    data = resp.json()
    assert "collaboration_id" in data
    assert "status" in data


@pytest.mark.anyio
async def test_api_get_collaboration_returns_200() -> None:
    mock_mgr, mock_session = _make_mock_manager()
    collab_id = mock_session.collaboration_id
    with patch(
        "app.api.v1.collaboration._get_collaboration_manager", return_value=mock_mgr
    ):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get(f"/api/v1/collaboration/{collab_id}")
    assert resp.status_code == 200
    data = resp.json()
    assert data["collaboration_id"] == collab_id


@pytest.mark.anyio
async def test_api_get_collaboration_404_unknown() -> None:
    mock_mgr = MagicMock()
    mock_mgr.get_session = MagicMock(return_value=None)
    with patch(
        "app.api.v1.collaboration._get_collaboration_manager", return_value=mock_mgr
    ):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get("/api/v1/collaboration/does-not-exist")
    assert resp.status_code == 404


@pytest.mark.anyio
async def test_api_get_timeline_returns_200() -> None:
    mock_mgr, mock_session = _make_mock_manager()
    collab_id = mock_session.collaboration_id
    with patch(
        "app.api.v1.collaboration._get_collaboration_manager", return_value=mock_mgr
    ):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get(f"/api/v1/collaboration/{collab_id}/timeline")
    assert resp.status_code == 200
    data = resp.json()
    assert "events" in data
    assert "total_events" in data


@pytest.mark.anyio
async def test_api_get_results_completed_returns_200() -> None:
    mock_mgr, mock_session = _make_mock_manager(status="COMPLETED")
    collab_id = mock_session.collaboration_id
    with patch(
        "app.api.v1.collaboration._get_collaboration_manager", return_value=mock_mgr
    ):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get(f"/api/v1/collaboration/{collab_id}/results")
    assert resp.status_code == 200
    data = resp.json()
    assert "narrative" in data
    assert "is_successful" in data


@pytest.mark.anyio
async def test_api_get_results_409_when_still_running() -> None:
    mock_mgr, mock_session = _make_mock_manager(status="RUNNING")
    collab_id = mock_session.collaboration_id
    with patch(
        "app.api.v1.collaboration._get_collaboration_manager", return_value=mock_mgr
    ):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get(f"/api/v1/collaboration/{collab_id}/results")
    assert resp.status_code == 409


@pytest.mark.anyio
async def test_api_get_workspace_returns_200() -> None:
    mock_mgr, mock_session = _make_mock_manager()
    collab_id = mock_session.collaboration_id
    with patch(
        "app.api.v1.collaboration._get_collaboration_manager", return_value=mock_mgr
    ):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get(f"/api/v1/collaboration/{collab_id}/workspace")
    assert resp.status_code == 200
    data = resp.json()
    assert "entries" in data
    assert "activity" in data


@pytest.mark.anyio
async def test_api_list_collaborations_returns_200() -> None:
    mock_mgr, mock_session = _make_mock_manager()
    with patch(
        "app.api.v1.collaboration._get_collaboration_manager", return_value=mock_mgr
    ):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get("/api/v1/collaboration")
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


@pytest.mark.anyio
async def test_api_start_503_when_kernel_not_initialized() -> None:
    from fastapi import HTTPException

    with patch(
        "app.api.v1.collaboration._get_collaboration_manager",
        side_effect=HTTPException(
            status_code=503, detail="Kernel not yet initialized."
        ),
    ):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post(
                "/api/v1/collaboration/start",
                json={"goal": "Test"},
            )
    assert resp.status_code == 503


# ═══════════════════════════════════════════════════════════════════════════════
# Regression / import tests
# ═══════════════════════════════════════════════════════════════════════════════


def test_collaboration_package_imports() -> None:
    """All public symbols are importable from app.collaboration."""
    from app.collaboration import (
        CollaborationManager,
        ConflictResolver,
        DependencyResolver,
        ResultMerger,
        SharedWorkspace,
        TaskCoordinator,
    )

    assert CollaborationManager is not None
    assert TaskCoordinator is not None
    assert DependencyResolver is not None
    assert ConflictResolver is not None
    assert SharedWorkspace is not None
    assert ResultMerger is not None


def test_existing_task_planner_unaffected() -> None:
    """CollaborationManager must not change TaskPlanner behaviour."""
    from app.employees.planner import TaskPlanner

    planner = TaskPlanner()
    plan = planner.plan("Build a REST API")
    assert plan.is_valid
    assert len(plan.tasks) > 0


def test_collab_task_to_dict_shape() -> None:
    task = _make_collab_task("My task", "researcher")
    d = task.to_dict()
    required = [
        "id",
        "title",
        "description",
        "employee_type",
        "dependencies",
        "workspace_key",
        "priority",
        "status",
        "worker_id",
        "output",
        "error",
        "started_at",
        "completed_at",
        "duration_ms",
    ]
    for k in required:
        assert k in d, f"Missing key: {k}"


def test_coordination_result_properties() -> None:
    tasks = [
        _success_task("T1", "researcher", "done"),
        _failed_task("T2", "developer"),
    ]
    result = CoordinationResult(
        collaboration_id="c1",
        tasks=tasks,
        started_at=datetime.now(UTC),
    )
    assert result.total == 2
    assert result.successful == 1
    assert result.failed == 1
    assert result.is_successful is False


def test_worker_info_to_dict() -> None:
    w = WorkerInfo(
        worker_id="w1",
        worker_type="developer",
        task_id="t1",
        task_title="Implement feature",
        status="WORKING",
        started_at=datetime.now(UTC),
    )
    d = w.to_dict()
    assert d["worker_id"] == "w1"
    assert d["status"] == "WORKING"
    assert "started_at" in d


def test_collaboration_session_to_dict() -> None:
    session = CollaborationSession(
        collaboration_id="collab-xyz",
        goal="Do something",
    )
    d = session.to_dict()
    assert d["collaboration_id"] == "collab-xyz"
    assert d["goal"] == "Do something"
    assert "status" in d
    assert "tasks" in d


@pytest.mark.anyio
async def test_workspace_force_claim_overrides_existing() -> None:
    ws = SharedWorkspace("c1")
    await ws.claim_resource("res", "worker-A")
    # Force override
    result = await ws.claim_resource("res", "worker-B", force=True)
    assert result is True
    assert await ws.resource_owner("res") == "worker-B"


def test_dependency_resolver_duplicate_ids_detected() -> None:
    resolver = DependencyResolver()
    tasks = [_dep_task("t1"), _dep_task("t1")]
    errors = resolver.validate(tasks)
    assert any("Duplicate" in e for e in errors)


@pytest.mark.anyio
async def test_collaboration_manager_single_task() -> None:
    """Edge case: single-task collaboration (no parallelism)."""
    mgr = _make_collaboration_manager(n_tasks=1)
    session = await mgr.start("Single task goal")
    assert session.status == CollaborationStatus.COMPLETED
    assert len(session.tasks) == 1


@pytest.mark.anyio
async def test_collaboration_manager_failed_employee_marks_session() -> None:
    """When the employee always fails, tasks should fail but session still completes."""
    mgr = _make_collaboration_manager(n_tasks=1, employee_success=False)
    session = await mgr.start("Failing task")
    # Session still COMPLETED (it ran to completion; individual tasks are FAILED)
    assert session.status == CollaborationStatus.COMPLETED
    assert session.merged_result is not None
    assert session.merged_result.failed_count == 1
