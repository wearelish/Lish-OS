"""Collaboration Engine — Sprint 16.

Multi-Agent Collaboration Engine for Lish OS.

Exports the six primary components so callers only need to import from
this package::

    from app.collaboration import (
        CollaborationManager,
        TaskCoordinator,
        DependencyResolver,
        ConflictResolver,
        SharedWorkspace,
        ResultMerger,
    )
"""

from app.collaboration.shared_workspace import SharedWorkspace
from app.collaboration.dependency_resolver import DependencyResolver
from app.collaboration.conflict_resolver import ConflictResolver
from app.collaboration.task_coordinator import TaskCoordinator
from app.collaboration.result_merger import ResultMerger
from app.collaboration.collaboration_manager import CollaborationManager

__all__ = [
    "CollaborationManager",
    "TaskCoordinator",
    "DependencyResolver",
    "ConflictResolver",
    "SharedWorkspace",
    "ResultMerger",
]
