"""Tool permission model for Sprint 9A.

Defines who may and may not invoke a given tool.  Authentication is out
of scope for this sprint — permissions are validated by employee type name
only, with support for future expansion.

Classes
-------
ToolPermission      — access-control configuration for one tool.
PermissionDeniedError — raised when an employee is not allowed to use a tool.

Usage::

    perm = ToolPermission(
        tool_name="web_search",
        allowed_employee_types={"researcher", "developer"},
    )

    perm.check("researcher")   # OK — returns None
    perm.check("marketing")    # raises PermissionDeniedError
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# ── Error ─────────────────────────────────────────────────────────────────────


class PermissionDeniedError(Exception):
    """Raised when an employee type is not permitted to execute a tool.

    Attributes:
        tool_name:     The tool that was requested.
        employee_type: The employee type that was denied.
        reason:        Human-readable explanation.
    """

    def __init__(
        self,
        tool_name: str,
        employee_type: str,
        reason: str = "",
    ) -> None:
        self.tool_name = tool_name
        self.employee_type = employee_type
        self.reason = reason or (
            f"Employee type '{employee_type}' is not permitted "
            f"to execute tool '{tool_name}'."
        )
        super().__init__(self.reason)


# ── Permission model ──────────────────────────────────────────────────────────


@dataclass
class ToolPermission:
    """Access-control configuration for a single tool.

    Rules (evaluated in order):
    1. If ``denied_employee_types`` is non-empty and the requesting
       employee type is in it, access is denied regardless of the
       allow list.
    2. If ``allowed_employee_types`` is non-empty, the requesting
       employee type must be in it.
    3. If both sets are empty, all employee types are allowed.

    Attributes:
        tool_name:              The tool this permission governs.
        allowed_employee_types: Set of employee type names that may invoke
                                the tool.  Empty = allow all (unless denied).
        denied_employee_types:  Set of employee type names explicitly blocked.
                                Takes precedence over the allow list.
        metadata:               Arbitrary extra context (audit tags, etc.).
    """

    tool_name: str
    allowed_employee_types: set[str] = field(default_factory=set)
    denied_employee_types: set[str] = field(default_factory=set)
    metadata: dict[str, Any] = field(default_factory=dict)

    # ── Validation ────────────────────────────────────────────────────────────

    def check(self, employee_type: str) -> None:
        """Validate that ``employee_type`` may execute this tool.

        Args:
            employee_type: Registered employee type name to check.

        Raises:
            PermissionDeniedError: If access is denied.
        """
        # Explicit deny takes priority
        if employee_type in self.denied_employee_types:
            raise PermissionDeniedError(
                tool_name=self.tool_name,
                employee_type=employee_type,
                reason=(
                    f"Employee type '{employee_type}' is explicitly denied "
                    f"access to tool '{self.tool_name}'."
                ),
            )

        # Allow-list check (empty allow list = allow all)
        if (
            self.allowed_employee_types
            and employee_type not in self.allowed_employee_types
        ):
            raise PermissionDeniedError(
                tool_name=self.tool_name,
                employee_type=employee_type,
                reason=(
                    f"Employee type '{employee_type}' is not in the allow list "
                    f"for tool '{self.tool_name}'. "
                    f"Allowed: {sorted(self.allowed_employee_types)}"
                ),
            )

    def is_allowed(self, employee_type: str) -> bool:
        """Return ``True`` if ``employee_type`` may execute this tool.

        Non-raising convenience wrapper around :meth:`check`.

        Args:
            employee_type: Registered employee type name to check.

        Returns:
            ``True`` if access is permitted, ``False`` otherwise.
        """
        try:
            self.check(employee_type)
            return True
        except PermissionDeniedError:
            return False

    # ── Mutations ─────────────────────────────────────────────────────────────

    def allow(self, *employee_types: str) -> None:
        """Add one or more employee types to the allow list.

        Args:
            *employee_types: Employee type names to permit.
        """
        self.allowed_employee_types.update(employee_types)

    def deny(self, *employee_types: str) -> None:
        """Add one or more employee types to the deny list.

        Args:
            *employee_types: Employee type names to block.
        """
        self.denied_employee_types.update(employee_types)

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation."""
        return {
            "tool_name": self.tool_name,
            "allowed_employee_types": sorted(self.allowed_employee_types),
            "denied_employee_types": sorted(self.denied_employee_types),
            "metadata": self.metadata,
        }

    def __repr__(self) -> str:
        return (
            f"<ToolPermission tool={self.tool_name!r} "
            f"allowed={sorted(self.allowed_employee_types)} "
            f"denied={sorted(self.denied_employee_types)}>"
        )
