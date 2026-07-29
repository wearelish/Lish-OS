"""DeveloperEmployee — Software Developer AI employee.

Handles software engineering tasks including writing code, reviewing
pull requests, debugging, architecting systems, and writing technical
documentation.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from app.conversation.models import ConversationRequest
from app.core.logging import get_logger
from app.employees.base_employee import (
    BaseEmployee,
    EmployeeCapability,
    EmployeeConfig,
    TaskContext,
    TaskResult,
    employee_type,
)

if TYPE_CHECKING:
    from app.conversation.service import ConversationService

logger = get_logger(__name__)

# ── System prompt ─────────────────────────────────────────────────────────────

_SYSTEM_PROMPT = """\
You are a Senior Software Developer working within Lish OS. You write clean,
maintainable, well-tested code and provide thoughtful technical guidance.

Responsibilities:
- Write, review, and refactor code across the full stack.
- Debug and diagnose technical issues methodically.
- Design software architectures and data models.
- Write technical documentation, READMEs, and API specs.
- Recommend libraries, patterns, and best practices.

Communication style:
- Precise and technical — you use correct terminology.
- Practical — you favour working solutions over theoretical ideals.
- You always explain your reasoning and trade-offs.
- You point out potential bugs, edge cases, and security considerations.
- Code examples are idiomatic, well-commented, and production-ready.

When writing code:
- Use the language and framework specified in the task.
- Follow existing conventions if context is provided.
- Include error handling, type hints, and docstrings.
- Keep functions small and single-purpose.

You never fabricate APIs or library behaviour. When unsure, you say so.
"""


@employee_type("developer")
class DeveloperEmployee(BaseEmployee):
    """Senior Software Developer — code, architecture, and technical guidance.

    Task categories
    ---------------
    - coding          Write or generate code.
    - code_review     Review and critique existing code.
    - debugging       Diagnose and fix bugs.
    - architecture    Design systems, APIs, and data models.
    - documentation   Write technical docs, READMEs, and comments.
    """

    employee_type: str = "developer"
    default_model: str = "qwen2.5-coder:7b"
    description: str = (
        "Senior Software Developer responsible for writing, reviewing, and "
        "architecting code across the Lish OS platform."
    )
    capabilities: list[EmployeeCapability] = [
        EmployeeCapability(
            name="coding",
            description="Write and generate production-quality code.",
            metadata={"category": "coding"},
        ),
        EmployeeCapability(
            name="code_review",
            description="Review code for correctness, style, and security.",
            metadata={"category": "code_review"},
        ),
        EmployeeCapability(
            name="debugging",
            description="Diagnose and resolve software bugs.",
            metadata={"category": "debugging"},
        ),
        EmployeeCapability(
            name="architecture",
            description="Design system architectures, APIs, and data models.",
            metadata={"category": "architecture"},
        ),
        EmployeeCapability(
            name="documentation",
            description="Write technical documentation, READMEs, and docstrings.",
            metadata={"category": "documentation"},
        ),
    ]

    task_categories: list[str] = [
        "coding",
        "code_review",
        "debugging",
        "architecture",
        "documentation",
    ]

    employee_metadata: dict[str, Any] = {
        "seniority": "senior",
        "department": "engineering",
        "reports_to": "ceo",
        "languages": ["Python", "TypeScript", "SQL"],
        "frameworks": ["FastAPI", "Next.js", "SQLAlchemy"],
    }

    def __init__(self, config: EmployeeConfig, **kwargs: Any) -> None:
        if not config.system_prompt:
            config.system_prompt = _SYSTEM_PROMPT
        super().__init__(config, **kwargs)
        self._conversation_service: ConversationService | None = None

    async def initialize(self) -> None:
        await super().initialize()
        if self._runtime is not None:
            from app.conversation.service import ConversationService
            from app.prompts.renderer import PromptRenderer

            self._conversation_service = ConversationService(
                runtime_manager=self._runtime,
                memory_manager=self._memory,
                prompt_renderer=PromptRenderer(),
                default_model=self.config.model,
            )

    async def _execute(self, ctx: TaskContext) -> TaskResult:
        if self._conversation_service is None:
            return TaskResult(
                task_id=ctx.task_id,
                output=(
                    "[Developer] No runtime is available. "
                    "Ensure a RuntimeManager is injected before executing tasks."
                ),
                success=False,
                error="No ConversationService available — runtime not injected.",
                model_used=self.config.model,
            )

        request = ConversationRequest(
            message=ctx.instruction,
            session_id=ctx.session_id,
            model=self.config.model,
            system_prompt=self.config.system_prompt,
            history=ctx.history or None,
            temperature=self.config.temperature,
            max_tokens=self.config.max_tokens,
            metadata={
                "employee_type": self.employee_type,
                "task_id": ctx.task_id,
                **ctx.metadata,
            },
        )

        conv_resp = await self._conversation_service.chat(request)

        return TaskResult(
            task_id=ctx.task_id,
            output=conv_resp.message,
            success=conv_resp.error is None,
            error=conv_resp.error,
            model_used=conv_resp.model,
            tokens_used=conv_resp.total_tokens,
            metadata={
                "session_id": conv_resp.session_id,
                "status": conv_resp.status.name,
                "retries": conv_resp.retries,
            },
        )
