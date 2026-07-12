"""Pydantic schemas for the Employee API endpoints.

These schemas are the contract between the API layer and its callers.
All business logic lives in the service layer; these are pure data shapes.

Schemas
-------
EmployeeCapabilitySchema      — a single capability declaration.
EmployeeConfigSchema          — configuration embedded in responses.
EmployeeSchema                — full employee instance representation.
EmployeeSummarySchema         — compact list-view representation.
EmployeeStatusSchema          — detailed status with metadata.
EmployeeTypeSchema            — registered type (class, not instance).
EmployeeListResponse          — paginated list of instances.
EmployeeTypeListResponse      — list of registered types.
StartEmployeeRequest          — request body for POST /employees.
StopEmployeeResponse          — response for DELETE /employees/{id}.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import Field

from app.schemas.base import BaseSchema


# ── Capability ────────────────────────────────────────────────────────────────


class EmployeeCapabilitySchema(BaseSchema):
    """A single capability declared by an employee type."""

    name: str = Field(description="Machine-readable capability identifier.")
    description: str = Field(default="", description="What this capability does.")
    tool_names: list[str] = Field(
        default_factory=list,
        description="Tool names required by this capability.",
    )
    metadata: dict[str, Any] = Field(
        default_factory=dict,
        description="Additional capability metadata.",
    )


# ── Employee instance schemas ─────────────────────────────────────────────────


class EmployeeSummarySchema(BaseSchema):
    """Compact view of an employee instance — used in list responses."""

    id: str = Field(description="Instance UUID.")
    name: str = Field(description="Display name.")
    role: str = Field(description="Role description.")
    type: str = Field(description="Registered employee type name.")
    model: str = Field(description="Ollama model tag in use.")
    state: str = Field(description="Current lifecycle state (e.g. IDLE, WORKING).")
    tasks_run: int = Field(description="Total tasks executed since start.")
    tasks_failed: int = Field(description="Total failed tasks since start.")


class EmployeeSchema(BaseSchema):
    """Full representation of a running employee instance."""

    id: str = Field(description="Instance UUID.")
    name: str = Field(description="Display name.")
    role: str = Field(description="Role description.")
    type: str = Field(description="Registered employee type name.")
    model: str = Field(description="Ollama model tag in use.")
    state: str = Field(description="Current lifecycle state.")
    description: str = Field(description="Employee type description.")
    capabilities: list[EmployeeCapabilitySchema] = Field(
        default_factory=list,
        description="Declared capabilities.",
    )
    tasks_run: int = Field(description="Total tasks executed since start.")
    tasks_failed: int = Field(description="Total failed tasks since start.")
    created_at: datetime = Field(description="When this instance was constructed.")
    started_at: datetime | None = Field(
        default=None,
        description="When start() was last called.",
    )


class EmployeeStatusSchema(BaseSchema):
    """Detailed status response for a single employee instance."""

    employee_id: str = Field(description="Instance UUID.")
    employee_type: str = Field(description="Registered type name.")
    name: str = Field(description="Display name.")
    role: str = Field(description="Role description.")
    model: str = Field(description="Model tag.")
    state: str = Field(description="Current lifecycle state.")
    description: str = Field(description="Employee type description.")
    capabilities: list[EmployeeCapabilitySchema] = Field(default_factory=list)
    tasks_run: int = Field(description="Tasks executed since start.")
    tasks_failed: int = Field(description="Failed tasks since start.")
    created_at: datetime = Field(description="Instance creation time.")
    started_at: datetime | None = Field(default=None)


# ── Type schemas ──────────────────────────────────────────────────────────────


class EmployeeTypeSchema(BaseSchema):
    """Metadata about a registered employee type (class, not instance)."""

    name: str = Field(description="Type identifier (e.g. ``'researcher'``).")
    class_name: str = Field(
        alias="class",
        description="Python class name.",
    )
    description: str = Field(description="Human-readable role description.")
    default_model: str = Field(description="Default Ollama model tag.")
    capabilities: list[EmployeeCapabilitySchema] = Field(default_factory=list)


# ── Request / Response envelopes ──────────────────────────────────────────────


class StartEmployeeRequest(BaseSchema):
    """Request body for POST /api/v1/employees."""

    type: str = Field(description="Registered employee type name to spawn.")
    name: str | None = Field(
        default=None,
        description="Display name for this instance (optional).",
    )
    role: str | None = Field(
        default=None,
        description="Role override (optional).",
    )
    model: str | None = Field(
        default=None,
        description="Model override (optional — defaults to type's default_model).",
    )
    temperature: float = Field(
        default=0.7,
        ge=0.0,
        le=2.0,
        description="Inference temperature.",
    )
    system_prompt: str = Field(
        default="",
        description="Base system prompt injected before every task.",
    )
    max_tokens: int = Field(
        default=2048,
        ge=1,
        le=32768,
        description="Maximum tokens per response.",
    )
    metadata: dict[str, Any] = Field(
        default_factory=dict,
        description="Arbitrary extra configuration.",
    )


class StartEmployeeResponse(BaseSchema):
    """Response body returned after successfully starting a new employee."""

    message: str = Field(description="Human-readable confirmation.")
    employee: EmployeeSchema = Field(description="The newly started employee.")


class StopEmployeeResponse(BaseSchema):
    """Response body returned after stopping an employee."""

    message: str = Field(description="Human-readable confirmation.")
    id: str = Field(description="ID of the stopped employee.")


class EmployeeListResponse(BaseSchema):
    """Response body for GET /api/v1/employees."""

    total: int = Field(description="Total number of running instances.")
    employees: list[EmployeeSummarySchema] = Field(
        description="Running employee instances."
    )


class EmployeeTypeListResponse(BaseSchema):
    """Response body for GET /api/v1/employees/types."""

    total: int = Field(description="Total number of registered types.")
    types: list[EmployeeTypeSchema] = Field(
        description="Registered employee types."
    )
