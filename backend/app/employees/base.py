"""Base AI employee interface (stub).

Defines the contract all AI digital employees must fulfil.
Concrete employee types (researcher, writer, developer, etc.) will
subclass ``BaseEmployee`` in future sprints and be stored as rows in
the ``employees`` database table.

No implementation is provided in Sprint 2 — only the interface and
placeholder data-class are defined so downstream modules can safely
import from this package.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass
class EmployeeConfig:
    """Configuration snapshot for a single AI employee instance.

    Attributes:
        id:          Unique identifier (UUID string).
        name:        Human-readable display name.
        role:        Job title / role description.
        model:       Ollama model tag to use (e.g. ``"llama3:8b"``).
        temperature: Inference temperature (0.0 = deterministic, 1.0 = creative).
        system_prompt: Optional base system prompt injected before every task.
        metadata:    Arbitrary extra configuration for subclasses.
    """

    id: str
    name: str
    role: str
    model: str = "llama3:8b"
    temperature: float = 0.7
    system_prompt: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)


class BaseEmployee(ABC):
    """Abstract base class for all AI digital employees.

    Every concrete employee must implement ``execute()`` which receives
    a free-form instruction string and returns a plain-text result.

    Args:
        config: The employee configuration snapshot.
    """

    def __init__(self, config: EmployeeConfig) -> None:
        self.config = config

    @abstractmethod
    async def execute(self, instruction: str, **context: Any) -> str:
        """Execute a task given a natural-language instruction.

        Args:
            instruction: The task description in natural language.
            **context:   Optional structured context (documents, data, etc.).

        Returns:
            A string result produced by the employee.
        """
        ...

    def __repr__(self) -> str:
        return (
            f"<{self.__class__.__name__} "
            f"id={self.config.id!r} "
            f"name={self.config.name!r} "
            f"role={self.config.role!r}>"
        )
