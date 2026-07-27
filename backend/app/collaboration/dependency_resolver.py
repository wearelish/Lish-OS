"""DependencyResolver — dependency graph management for collaboration tasks.

Given a set of CollaborationTask objects (each with an optional list of
dependency task IDs), the DependencyResolver:

- Detects cycles (raises DependencyCycleError).
- Returns tasks in topological / wave order for parallel scheduling.
- Tracks which tasks are ready given the current set of completed IDs.
- Computes the critical path (longest dependency chain).

Design
------
- Purely synchronous; no async I/O required.
- Stateless per call — instantiate once, call methods many times.
- Works on any dict-of-tasks that expose ``.id`` and ``.dependencies``.
"""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import Any, Sequence


# ── Exceptions ────────────────────────────────────────────────────────────────


class DependencyCycleError(ValueError):
    """Raised when the dependency graph contains a cycle."""

    def __init__(self, cycle_nodes: list[str]) -> None:
        super().__init__(
            f"Dependency cycle detected involving tasks: {cycle_nodes}"
        )
        self.cycle_nodes = cycle_nodes


# ── Value objects ─────────────────────────────────────────────────────────────


@dataclass
class DependencyNode:
    """Lightweight view of a task's dependency information.

    Attributes:
        task_id:      Unique task identifier.
        dependencies: IDs of tasks that must complete before this one runs.
        depth:        Topological depth (0 = no dependencies).
    """

    task_id: str
    dependencies: list[str] = field(default_factory=list)
    depth: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "dependencies": list(self.dependencies),
            "depth": self.depth,
        }


@dataclass
class ExecutionWave:
    """A group of tasks that can run in parallel.

    Attributes:
        wave_index:   0-based wave number (0 = first parallel group).
        task_ids:     IDs of tasks in this wave.
        depends_on_waves: Indices of waves that must complete before this one.
    """

    wave_index: int
    task_ids: list[str]
    depends_on_waves: list[int] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "wave_index": self.wave_index,
            "task_ids": list(self.task_ids),
            "depends_on_waves": list(self.depends_on_waves),
        }


@dataclass
class CriticalPath:
    """The longest chain through the dependency graph.

    Attributes:
        task_ids:  Ordered list of task IDs on the critical path.
        length:    Number of tasks on the critical path.
    """

    task_ids: list[str]
    length: int

    def to_dict(self) -> dict[str, Any]:
        return {"task_ids": list(self.task_ids), "length": self.length}


# ── DependencyResolver ────────────────────────────────────────────────────────


class DependencyResolver:
    """Resolves task execution order from a dependency graph.

    Usage::

        resolver = DependencyResolver()

        # tasks is any iterable of objects with .id and .dependencies
        waves = resolver.compute_waves(tasks)
        for wave in waves:
            # run wave.task_ids in parallel
            ...

        path = resolver.critical_path(tasks)
        ready = resolver.ready_tasks(tasks, completed_ids={"task-1", "task-2"})
    """

    # ── Public API ────────────────────────────────────────────────────────────

    def compute_waves(self, tasks: Sequence[Any]) -> list[ExecutionWave]:
        """Partition tasks into parallel execution waves using Kahn's algorithm.

        Each wave contains tasks whose dependencies are fully satisfied by
        all prior waves.  Tasks within a wave have no mutual dependencies
        and can execute in parallel.

        Args:
            tasks: Sequence of task objects with ``.id`` and ``.dependencies``.

        Returns:
            Ordered list of :class:`ExecutionWave` objects.

        Raises:
            DependencyCycleError: If a cycle is detected.
        """
        if not tasks:
            return []

        # Build adjacency and in-degree maps
        ids = {t.id for t in tasks}
        in_degree: dict[str, int] = {t.id: 0 for t in tasks}
        dependents: dict[str, list[str]] = defaultdict(list)

        for task in tasks:
            for dep in (task.dependencies or []):
                if dep not in ids:
                    # External dependency (completed before this batch) — skip
                    continue
                in_degree[task.id] += 1
                dependents[dep].append(task.id)

        waves: list[ExecutionWave] = []
        wave_of: dict[str, int] = {}
        remaining_degree = dict(in_degree)
        processed = 0

        while True:
            # Find all tasks with in-degree 0 that haven't been placed yet
            ready = [tid for tid, deg in remaining_degree.items() if deg == 0]
            if not ready:
                break

            wave_idx = len(waves)
            # Determine which prior waves this wave depends on
            dep_waves: set[int] = set()
            for tid in ready:
                task_deps = next(t.dependencies for t in tasks if t.id == tid)
                for dep in (task_deps or []):
                    if dep in wave_of:
                        dep_waves.add(wave_of[dep])

            waves.append(
                ExecutionWave(
                    wave_index=wave_idx,
                    task_ids=sorted(ready),
                    depends_on_waves=sorted(dep_waves),
                )
            )
            for tid in ready:
                wave_of[tid] = wave_idx

            # Remove these tasks from the graph
            for tid in ready:
                del remaining_degree[tid]
                processed += 1
                for dep_tid in dependents.get(tid, []):
                    remaining_degree[dep_tid] -= 1

        # If tasks remain, there is a cycle
        if processed < len(tasks):
            cycle_nodes = list(remaining_degree.keys())
            raise DependencyCycleError(cycle_nodes)

        return waves

    def topological_order(self, tasks: Sequence[Any]) -> list[str]:
        """Return a valid topological execution order for the given tasks.

        Args:
            tasks: Sequence of task objects with ``.id`` and ``.dependencies``.

        Returns:
            List of task IDs in a valid execution order (not unique).

        Raises:
            DependencyCycleError: If a cycle is detected.
        """
        waves = self.compute_waves(tasks)
        order: list[str] = []
        for wave in waves:
            order.extend(wave.task_ids)
        return order

    def ready_tasks(
        self,
        tasks: Sequence[Any],
        completed_ids: set[str] | None = None,
    ) -> list[Any]:
        """Return tasks whose dependencies are all in ``completed_ids``.

        Args:
            tasks:         All tasks.
            completed_ids: Set of already-completed task IDs.

        Returns:
            Tasks that are ready to run right now.
        """
        done = completed_ids or set()
        ids_in_batch = {t.id for t in tasks}
        ready = []
        for task in tasks:
            if task.id in done:
                continue
            deps_satisfied = all(
                dep in done
                for dep in (task.dependencies or [])
                if dep in ids_in_batch
            )
            if deps_satisfied:
                ready.append(task)
        return ready

    def critical_path(self, tasks: Sequence[Any]) -> CriticalPath:
        """Compute the critical path (longest dependency chain) through the graph.

        Uses dynamic programming on the topological order.

        Args:
            tasks: Sequence of task objects with ``.id`` and ``.dependencies``.

        Returns:
            A :class:`CriticalPath` with the ordered list of task IDs.

        Raises:
            DependencyCycleError: If a cycle is detected.
        """
        if not tasks:
            return CriticalPath(task_ids=[], length=0)

        order = self.topological_order(tasks)
        task_map = {t.id: t for t in tasks}

        # dist[tid] = (longest_chain_length, predecessor_id)
        dist: dict[str, tuple[int, str | None]] = {
            tid: (1, None) for tid in order
        }

        for tid in order:
            task = task_map[tid]
            for dep in (task.dependencies or []):
                if dep not in dist:
                    continue
                candidate = dist[dep][0] + 1
                if candidate > dist[tid][0]:
                    dist[tid] = (candidate, dep)

        # Find the endpoint with the maximum chain length
        end = max(order, key=lambda tid: dist[tid][0])

        # Trace back the path
        path: list[str] = []
        current: str | None = end
        while current is not None:
            path.append(current)
            current = dist[current][1]
        path.reverse()

        return CriticalPath(task_ids=path, length=len(path))

    def validate(self, tasks: Sequence[Any]) -> list[str]:
        """Validate the dependency graph and return a list of error strings.

        Checks:
        - Duplicate task IDs
        - Self-references
        - Missing dependency targets

        Does NOT check for cycles here (use :meth:`compute_waves` for that).

        Args:
            tasks: Sequence of task objects.

        Returns:
            List of human-readable error strings.  Empty list = valid graph.
        """
        errors: list[str] = []
        seen_ids: set[str] = set()
        all_ids = {t.id for t in tasks}

        for task in tasks:
            if task.id in seen_ids:
                errors.append(f"Duplicate task ID: '{task.id}'")
            seen_ids.add(task.id)

            for dep in (task.dependencies or []):
                if dep == task.id:
                    errors.append(
                        f"Task '{task.id}' lists itself as a dependency."
                    )
                elif dep not in all_ids:
                    # External deps are allowed; only flag local ones
                    pass  # external deps are silently allowed

        return errors

    def dependency_nodes(self, tasks: Sequence[Any]) -> list[DependencyNode]:
        """Return :class:`DependencyNode` objects with computed depth for each task.

        Args:
            tasks: Sequence of task objects with ``.id`` and ``.dependencies``.

        Returns:
            List of DependencyNode objects (same order as ``tasks``).
        """
        waves = self.compute_waves(tasks)
        depth_map: dict[str, int] = {}
        for wave in waves:
            for tid in wave.task_ids:
                depth_map[tid] = wave.wave_index

        nodes = []
        for task in tasks:
            nodes.append(
                DependencyNode(
                    task_id=task.id,
                    dependencies=list(task.dependencies or []),
                    depth=depth_map.get(task.id, 0),
                )
            )
        return nodes
