"""EmployeeService — business logic for the Employee API.

The service layer sits between the API endpoints and the EmployeeManager.
It translates raw request data into typed domain operations and typed
response schemas.

The API layer never touches the EmployeeManager directly — it always
goes through this service, keeping business rules in one place.

Usage::

    from app.services.employee import EmployeeService
    from app.employees.employee_manager import EmployeeManager

    svc = EmployeeService(manager=employee_manager)
    response = await svc.start_employee(request)
    listing  = await svc.list_employees()
    status   = await svc.get_employee_status(instance_id)
    await svc.stop_employee(instance_id)
"""

from __future__ import annotations

from typing import Any

from app.employees.employee_manager import EmployeeManager
from app.schemas.employee import (
    EmployeeCapabilitySchema,
    EmployeeListResponse,
    EmployeeSchema,
    EmployeeStatusSchema,
    EmployeeSummarySchema,
    EmployeeTypeListResponse,
    EmployeeTypeSchema,
    StartEmployeeRequest,
    StartEmployeeResponse,
    StopEmployeeResponse,
)
from app.services.base import BaseService


class EmployeeService(BaseService):
    """Orchestrates employee CRUD and status operations.

    Args:
        manager: The application-level :class:`EmployeeManager`.
    """

    def __init__(self, manager: EmployeeManager) -> None:
        super().__init__()
        self._manager = manager

    # ── Employees (instances) ─────────────────────────────────────────────────

    async def start_employee(
        self, request: StartEmployeeRequest
    ) -> StartEmployeeResponse:
        """Spawn a new employee instance.

        Args:
            request: Validated start request.

        Returns:
            :class:`StartEmployeeResponse` with the new employee's details.

        Raises:
            KeyError:     If the requested type is not registered.
            RuntimeError: If the manager is not initialized.
        """
        employee = await self._manager.start_employee(
            type_name=request.type,
            name=request.name,
            role=request.role,
            model=request.model,
            temperature=request.temperature,
            system_prompt=request.system_prompt,
            max_tokens=request.max_tokens,
            metadata=request.metadata,
        )
        self._logger.info(
            "employee started",
            type=request.type,
            id=employee.config.id,
            name=employee.config.name,
        )
        return StartEmployeeResponse(
            message=f"Employee '{employee.config.name}' started successfully.",
            employee=self._to_employee_schema(employee.to_dict()),
        )

    async def list_employees(self) -> EmployeeListResponse:
        """Return a summary list of all running employee instances.

        Returns:
            :class:`EmployeeListResponse` with total count and summaries.
        """
        raw = self._manager.list_instances()
        summaries = [self._to_summary_schema(e) for e in raw]
        self._logger.debug("employees listed", count=len(summaries))
        return EmployeeListResponse(
            total=len(summaries),
            employees=summaries,
        )

    async def get_employee_status(self, instance_id: str) -> EmployeeStatusSchema:
        """Return the full status snapshot for a specific employee instance.

        Args:
            instance_id: The ``config.id`` UUID of the target instance.

        Returns:
            :class:`EmployeeStatusSchema`.

        Raises:
            KeyError: If the instance is not found.
        """
        raw = self._manager.get_status(instance_id)
        self._logger.debug("employee status fetched", id=instance_id)
        return self._to_status_schema(raw)

    async def stop_employee(self, instance_id: str) -> StopEmployeeResponse:
        """Stop a running employee instance.

        Args:
            instance_id: The ``config.id`` UUID of the instance to stop.

        Returns:
            :class:`StopEmployeeResponse`.

        Raises:
            KeyError: If the instance is not found.
        """
        await self._manager.stop_employee(instance_id)
        self._logger.info("employee stopped", id=instance_id)
        return StopEmployeeResponse(
            message=f"Employee '{instance_id}' stopped successfully.",
            id=instance_id,
        )

    async def restart_employee(self, instance_id: str) -> EmployeeStatusSchema:
        """Restart an employee in ERROR or IDLE state.

        Args:
            instance_id: The ``config.id`` UUID of the instance.

        Returns:
            Updated :class:`EmployeeStatusSchema`.

        Raises:
            KeyError:     If the instance is not found.
            RuntimeError: If the instance is WORKING.
        """
        await self._manager.restart_employee(instance_id)
        raw = self._manager.get_status(instance_id)
        self._logger.info("employee restarted", id=instance_id)
        return self._to_status_schema(raw)

    # ── Types ─────────────────────────────────────────────────────────────────

    async def list_types(self) -> EmployeeTypeListResponse:
        """Return metadata for all registered employee types.

        Returns:
            :class:`EmployeeTypeListResponse`.
        """
        raw = self._manager.list_types()
        types = [self._to_type_schema(t) for t in raw]
        self._logger.debug("employee types listed", count=len(types))
        return EmployeeTypeListResponse(total=len(types), types=types)

    # ── Health ────────────────────────────────────────────────────────────────

    async def health(self) -> dict[str, Any]:
        """Return the manager health summary."""
        return await self._manager.health()

    # ── Private schema builders ───────────────────────────────────────────────

    @staticmethod
    def _to_capability_schema(raw: dict[str, Any]) -> EmployeeCapabilitySchema:
        return EmployeeCapabilitySchema(
            name=raw.get("name", ""),
            description=raw.get("description", ""),
            tool_names=raw.get("tool_names", []),
            metadata=raw.get("metadata", {}),
        )

    def _to_summary_schema(self, raw: dict[str, Any]) -> EmployeeSummarySchema:
        return EmployeeSummarySchema(
            id=raw["id"],
            name=raw["name"],
            role=raw["role"],
            type=raw["type"],
            model=raw["model"],
            state=raw["state"],
            tasks_run=raw.get("tasks_run", 0),
            tasks_failed=raw.get("tasks_failed", 0),
        )

    def _to_employee_schema(self, raw: dict[str, Any]) -> EmployeeSchema:
        caps = [self._to_capability_schema(c) for c in raw.get("capabilities", [])]
        return EmployeeSchema(
            id=raw["id"],
            name=raw["name"],
            role=raw["role"],
            type=raw["type"],
            model=raw["model"],
            state=raw["state"],
            description=raw.get("description", ""),
            capabilities=caps,
            tasks_run=raw.get("tasks_run", 0),
            tasks_failed=raw.get("tasks_failed", 0),
            created_at=raw["created_at"],
            started_at=raw.get("started_at"),
        )

    def _to_status_schema(self, raw: dict[str, Any]) -> EmployeeStatusSchema:
        caps = [self._to_capability_schema(c) for c in raw.get("capabilities", [])]
        return EmployeeStatusSchema(
            employee_id=raw["employee_id"],
            employee_type=raw["employee_type"],
            name=raw["name"],
            role=raw["role"],
            model=raw["model"],
            state=raw["state"],
            description=raw.get("description", ""),
            capabilities=caps,
            tasks_run=raw.get("tasks_run", 0),
            tasks_failed=raw.get("tasks_failed", 0),
            created_at=raw["created_at"],
            started_at=raw.get("started_at"),
        )

    def _to_type_schema(self, raw: dict[str, Any]) -> EmployeeTypeSchema:
        caps = [self._to_capability_schema(c) for c in raw.get("capabilities", [])]
        return EmployeeTypeSchema.model_validate(
            {
                "name": raw["name"],
                "class": raw.get("class", ""),
                "description": raw.get("description", ""),
                "default_model": raw.get("default_model", ""),
                "capabilities": [c.model_dump() for c in caps],
            }
        )
