"""Kernel status endpoint — GET /api/v1/kernel/status

Exposes the AI Kernel's aggregate health report through the REST API.
This endpoint is informational — it never raises 5xx even when the
kernel is degraded, because the kernel being initialised or offline is
a valid (not error) application state during startup.

Routes
------
GET /api/v1/kernel/status  — full kernel health report
GET /api/v1/kernel/runtimes — registered runtimes
GET /api/v1/kernel/tools    — registered tools
GET /api/v1/kernel/employees — registered employee types
"""

from typing import Any

from fastapi import APIRouter

from app.core.logging import get_logger

router = APIRouter(prefix="/kernel", tags=["kernel"])
logger = get_logger(__name__)


@router.get(
    "/status",
    summary="Kernel status",
    response_description="Aggregate health report for all AI Kernel subsystems.",
)
async def kernel_status() -> dict[str, Any]:
    """Return the current health report of the AI Kernel.

    Reports the lifecycle state of each subsystem (RuntimeManager,
    MemoryManager, ToolManager, EmployeeRegistry, Orchestrator) and
    the health of each registered runtime.

    This endpoint never blocks startup — if the kernel has not yet been
    initialised it returns ``{"status": "offline"}``.
    """
    from app.kernel import kernel  # late import — avoids circular deps

    report = await kernel.health()
    logger.debug("kernel status requested", status=report.get("status"))
    return report


@router.get(
    "/runtimes",
    summary="Registered runtimes",
    response_description="Names and health of all registered inference runtimes.",
)
async def kernel_runtimes() -> dict[str, Any]:
    """Return registered runtimes and their health status."""
    from app.kernel import kernel

    if not kernel.is_initialized or kernel.runtime_manager is None:
        return {"initialized": False, "runtimes": {}}

    return {
        "initialized": True,
        "default": kernel.runtime_manager.default_runtime_name,
        "runtimes": await kernel.runtime_manager.health(),
    }


@router.get(
    "/tools",
    summary="Registered tools",
    response_description="Names and schemas of all registered tools.",
)
async def kernel_tools() -> dict[str, Any]:
    """Return the names and JSON schemas of all registered tools."""
    from app.kernel import kernel

    if not kernel.is_initialized or kernel.tool_manager is None:
        return {"initialized": False, "tools": []}

    return {
        "initialized": True,
        "tools": kernel.tool_manager.all_schemas(),
    }


@router.get(
    "/employees",
    summary="Registered employee types",
    response_description="Names and metadata of all registered employee types.",
)
async def kernel_employees() -> dict[str, Any]:
    """Return the registered AI employee types and their metadata."""
    from app.kernel import kernel

    if not kernel.is_initialized or kernel.employee_registry is None:
        return {"initialized": False, "employee_types": []}

    return {
        "initialized": True,
        "employee_types": kernel.employee_registry.all_type_info(),
    }
