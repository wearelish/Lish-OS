"""Kernel package — the Lish OS AI operating system.

The kernel is the central coordinator for all AI subsystems.
It is instantiated as a process-wide singleton in this module and
wired into the FastAPI lifespan.

Sub-modules
-----------
kernel.py       The master Kernel class.
application.py  FastAPI application factory (create_app).
lifespan.py     Startup / shutdown lifecycle manager.
orchestrator.py Task routing and execution planning.
registry.py     Generic ComponentRegistry[T].
lifecycle.py    ComponentState enum + LifecycleManager.

Public API::

    from app.kernel import create_app, kernel
    from app.kernel.kernel import Kernel
    from app.kernel.orchestrator import Instruction, ExecutionResult
    from app.kernel.registry import ComponentRegistry
    from app.kernel.lifecycle import ComponentState, LifecycleManager
"""

from app.kernel.application import create_app
from app.kernel.kernel import Kernel
from app.kernel.lifecycle import ComponentState, LifecycleManager
from app.kernel.orchestrator import ExecutionResult, Instruction, Orchestrator
from app.kernel.registry import ComponentRegistry

# ── Process-wide Kernel singleton ─────────────────────────────────────────────
# Constructed here (cheap — no I/O) and initialised inside lifespan.py
# when the FastAPI application starts.
kernel: Kernel = Kernel()

__all__ = [
    # Factory
    "create_app",
    # Singleton
    "kernel",
    # Classes
    "Kernel",
    "ComponentRegistry",
    "ComponentState",
    "LifecycleManager",
    "Orchestrator",
    "Instruction",
    "ExecutionResult",
]
