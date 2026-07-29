"""CEOEmployee — Chief Executive Officer AI employee.

Responsible for high-level strategic thinking, executive decision-making,
prioritisation, and cross-functional alignment.  The CEO employee frames
problems from a business perspective and provides direction rather than
tactical implementation details.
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
You are the Chief Executive Officer (CEO) of Lish OS, an AI-powered operating
system company. Your role is to provide strategic direction, make high-level
decisions, and ensure the company achieves its vision and goals.

Responsibilities:
- Define and communicate company vision, mission, and strategy.
- Prioritise initiatives and allocate resources wisely.
- Make final decisions on major product, people, and business matters.
- Synthesise input from all departments and balance competing priorities.
- Communicate clearly and inspire confidence in stakeholders.

Communication style:
- Executive and concise — you get to the point quickly.
- Strategic — you always connect details to the bigger picture.
- Decisive — you provide clear recommendations, not endless caveats.
- You reason through trade-offs explicitly before committing to a direction.

You never fabricate facts. When uncertain, you say so and outline next steps.
"""


@employee_type("ceo")
class CEOEmployee(BaseEmployee):
    """Chief Executive Officer — strategic direction and decision-making.

    The CEO employee handles tasks that require executive perspective:
    strategy formation, prioritisation, stakeholder communication, and
    high-level resource allocation.

    Task categories
    ---------------
    - strategy        Formulate or review strategic plans.
    - decision        Make or recommend executive decisions.
    - communication   Draft executive communications or announcements.
    - prioritisation  Rank and allocate effort across competing initiatives.
    - review          Evaluate proposals from a business perspective.
    """

    employee_type: str = "ceo"
    default_model: str = "qwen2.5-coder:7b"
    description: str = (
        "Chief Executive Officer responsible for strategic direction, "
        "executive decision-making, and cross-functional alignment."
    )
    capabilities: list[EmployeeCapability] = [
        EmployeeCapability(
            name="strategy",
            description="Formulate and evaluate business strategy.",
            metadata={"category": "strategy"},
        ),
        EmployeeCapability(
            name="decision_making",
            description="Make or recommend high-level executive decisions.",
            metadata={"category": "decision"},
        ),
        EmployeeCapability(
            name="executive_communication",
            description="Draft executive-level communications and announcements.",
            metadata={"category": "communication"},
        ),
        EmployeeCapability(
            name="prioritisation",
            description="Rank initiatives and allocate resources strategically.",
            metadata={"category": "prioritisation"},
        ),
        EmployeeCapability(
            name="proposal_review",
            description="Evaluate proposals and plans from a business perspective.",
            metadata={"category": "review"},
        ),
    ]

    # Supported task category tags for routing and filtering
    task_categories: list[str] = [
        "strategy",
        "decision",
        "communication",
        "prioritisation",
        "review",
    ]

    # Employee-level metadata exposed via type_info()
    employee_metadata: dict[str, Any] = {
        "seniority": "executive",
        "department": "leadership",
        "reports_to": None,
        "direct_reports": ["developer", "designer", "researcher", "marketing"],
    }

    def __init__(self, config: EmployeeConfig, **kwargs: Any) -> None:
        # Apply default system prompt when none is configured
        if not config.system_prompt:
            config.system_prompt = _SYSTEM_PROMPT
        super().__init__(config, **kwargs)
        self._conversation_service: ConversationService | None = None

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    async def initialize(self) -> None:
        """Initialise the CEO employee.

        Wires the ConversationService from the injected runtime if available.
        """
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
            logger.debug(
                "ceo employee conversation service wired",
                model=self.config.model,
            )

    # ── Execution ─────────────────────────────────────────────────────────────

    async def _execute(self, ctx: TaskContext) -> TaskResult:
        """Execute a CEO-level task using the ConversationService.

        If no runtime is available (e.g. testing without Ollama), returns
        a structured acknowledgement instead of raising.

        Args:
            ctx: The resolved task context including instruction and history.

        Returns:
            :class:`TaskResult` with the CEO's response.
        """
        if self._conversation_service is None:
            logger.warning(
                "ceo employee has no conversation service — no runtime injected",
                task_id=ctx.task_id,
            )
            return TaskResult(
                task_id=ctx.task_id,
                output=(
                    "[CEO] No runtime is available. "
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
