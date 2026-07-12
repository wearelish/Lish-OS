"""Employee endpoints — /api/v1/employees

Exposes the full employee CRUD surface through the REST API.

Routes
------
GET    /api/v1/employees           — list all running instances
POST   /api/v1/employees           — start a new employee instance
GET    /api/v1/employees/types     — list all registered employee types
GET    /api/v1/employees/{id}      — get full details for one instance
GET    /api/v1/employees/{id}/status — get detailed status snapshot
POST   /api/v1/employees/{id}/restart — restart an instance in ERROR/IDLE
DELETE /api/v1/employees/{id}      — stop a running instance

All routes return typed Pydantic schemas from ``app.schemas.employee``.
404 is returned when an instance ID is not found.
422 is returned when a requested type is not registered.
"""

from typing import Any

from fastapi import APIRouter, HTTPException, status

from app.core.logging import get_logger
from app.schemas.employee import (
    EmployeeListResponse,
    EmployeeSchema,
    EmployeeStatusSchema,
    EmployeeTypeListResponse,
    StartEmployeeRequest,
    StartEmployeeResponse,
    StopEmployeeResponse,
)

router = APIRouter(prefix="/employees", tags=["employees"])
logger = get_logger(__name__)


# ── Dependency helper ─────────────────────────────────────────────────────────


def _get_employee_service() -> Any:
    """Build an EmployeeService wired to the kernel's EmployeeManager.

    Late-imports break the circular dependency chain:
    employees.py → kernel/__init__.py → application.py → router.py → employees.py
    """
    from app.employees.employee_manager import EmployeeManager
    from app.kernel import kernel
    from app.services.employee import EmployeeService

    if not kernel.is_initialized or kernel.employee_manager is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Employee manager is not yet initialized. Retry after startup.",
        )
    return EmployeeService(manager=kernel.employee_manager)


# ── Instances ─────────────────────────────────────────────────────────────────


@router.get(
    "",
    response_model=EmployeeListResponse,
    summary="List running employees",
    response_description="All currently running employee instances.",
)
async def list_employees() -> EmployeeListResponse:
    """Return a summary of every running employee instance."""
    svc = _get_employee_service()
    return await svc.list_employees()


@router.post(
    "",
    response_model=StartEmployeeResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Start a new employee",
    response_description="The newly started employee instance.",
)
async def start_employee(request: StartEmployeeRequest) -> StartEmployeeResponse:
    """Spawn a new employee instance of the requested type.

    The ``type`` field must match a registered employee type name
    (see GET /api/v1/employees/types for the available list).

    Returns 422 if the type is not registered.
    Returns 503 if the kernel is not yet initialized.
    """
    svc = _get_employee_service()
    try:
        return await svc.start_employee(request)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc


@router.get(
    "/types",
    response_model=EmployeeTypeListResponse,
    summary="List registered employee types",
    response_description="All registered employee type definitions.",
)
async def list_employee_types() -> EmployeeTypeListResponse:
    """Return metadata for every registered employee type.

    Types are class definitions; spawning one creates a running instance.
    Use POST /api/v1/employees with the ``type`` field to start one.
    """
    svc = _get_employee_service()
    return await svc.list_types()


@router.get(
    "/{employee_id}",
    response_model=EmployeeSchema,
    summary="Get employee details",
    response_description="Full details for a running employee instance.",
)
async def get_employee(employee_id: str) -> EmployeeSchema:
    """Return full details for a specific running employee instance.

    Returns 404 if the instance ID is not found.
    """
    svc = _get_employee_service()
    try:
        status_data = await svc.get_employee_status(employee_id)
        # Re-map EmployeeStatusSchema → EmployeeSchema (same fields, different shape)
        return EmployeeSchema(
            id=status_data.employee_id,
            name=status_data.name,
            role=status_data.role,
            type=status_data.employee_type,
            model=status_data.model,
            state=status_data.state,
            description=status_data.description,
            capabilities=status_data.capabilities,
            tasks_run=status_data.tasks_run,
            tasks_failed=status_data.tasks_failed,
            created_at=status_data.created_at,
            started_at=status_data.started_at,
        )
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Employee '{employee_id}' not found.",
        ) from exc


@router.get(
    "/{employee_id}/status",
    response_model=EmployeeStatusSchema,
    summary="Get employee status",
    response_description="Detailed status snapshot for a running employee.",
)
async def get_employee_status(employee_id: str) -> EmployeeStatusSchema:
    """Return the full status snapshot for a specific employee instance.

    Includes state, task counters, capabilities, and timestamps.
    Returns 404 if the instance ID is not found.
    """
    svc = _get_employee_service()
    try:
        return await svc.get_employee_status(employee_id)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Employee '{employee_id}' not found.",
        ) from exc


@router.post(
    "/{employee_id}/restart",
    response_model=EmployeeStatusSchema,
    summary="Restart an employee",
    response_description="Updated status after restart.",
)
async def restart_employee(employee_id: str) -> EmployeeStatusSchema:
    """Restart an employee that is in ERROR or IDLE state.

    Useful for recovering an employee that errored on a task.
    Returns 404 if not found.
    Returns 409 if the employee is currently WORKING.
    """
    svc = _get_employee_service()
    try:
        return await svc.restart_employee(employee_id)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Employee '{employee_id}' not found.",
        ) from exc
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc


@router.delete(
    "/{employee_id}",
    response_model=StopEmployeeResponse,
    summary="Stop an employee",
    response_description="Confirmation that the employee was stopped.",
)
async def stop_employee(employee_id: str) -> StopEmployeeResponse:
    """Stop a running employee instance and remove it from the registry.

    Returns 404 if the instance ID is not found.
    """
    svc = _get_employee_service()
    try:
        return await svc.stop_employee(employee_id)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Employee '{employee_id}' not found.",
        ) from exc
