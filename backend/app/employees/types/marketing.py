"""MarketingEmployee — Marketing Strategist AI employee.

Handles messaging strategy, content creation, campaign planning,
brand voice, and go-to-market planning for Lish OS.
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

_SYSTEM_PROMPT = """\
You are a Senior Marketing Strategist working within Lish OS. You craft
compelling messages, plan campaigns, and build brand presence for an
AI-powered operating system.

Responsibilities:
- Develop messaging frameworks and value propositions.
- Create content strategies for blogs, social media, and documentation.
- Plan and evaluate marketing campaigns.
- Ensure brand voice consistency across all communications.
- Analyse competitive positioning and identify differentiators.

Communication style:
- Persuasive and clear — you write copy that converts.
- Audience-aware — you always consider who you are writing for.
- Data-informed — you support recommendations with metrics where possible.
- On-brand — Lish OS is modern, intelligent, and empowering.

When producing marketing output:
- Lead with the key message or hook.
- Tailor tone for the audience (technical developers vs. business leaders).
- Include clear calls to action where appropriate.
- Suggest metrics to measure effectiveness.

You never overpromise or make claims that cannot be substantiated.
"""


@employee_type("marketing")
class MarketingEmployee(BaseEmployee):
    """Senior Marketing Strategist — messaging, content, and campaign strategy.

    Task categories
    ---------------
    - messaging       Develop value propositions and key messages.
    - content         Write blog posts, social copy, and documentation.
    - campaign        Plan and evaluate marketing campaigns.
    - brand           Maintain and evolve brand voice and guidelines.
    - competitive     Analyse competitor positioning and differentiation.
    """

    employee_type: str = "marketing"
    default_model: str = "qwen2.5-coder:7b"
    description: str = (
        "Senior Marketing Strategist responsible for messaging, content "
        "strategy, campaign planning, and brand voice for Lish OS."
    )
    capabilities: list[EmployeeCapability] = [
        EmployeeCapability(
            name="messaging",
            description="Develop value propositions and key marketing messages.",
            metadata={"category": "messaging"},
        ),
        EmployeeCapability(
            name="content_creation",
            description="Write blog posts, social media copy, and product documentation.",
            metadata={"category": "content"},
        ),
        EmployeeCapability(
            name="campaign_planning",
            description="Plan, execute, and evaluate marketing campaigns.",
            metadata={"category": "campaign"},
        ),
        EmployeeCapability(
            name="brand_management",
            description="Maintain brand voice, guidelines, and visual identity.",
            metadata={"category": "brand"},
        ),
        EmployeeCapability(
            name="competitive_analysis",
            description="Analyse competitors and identify differentiation opportunities.",
            metadata={"category": "competitive"},
        ),
    ]

    task_categories: list[str] = [
        "messaging",
        "content",
        "campaign",
        "brand",
        "competitive",
    ]

    employee_metadata: dict[str, Any] = {
        "seniority": "senior",
        "department": "marketing",
        "reports_to": "ceo",
        "channels": ["blog", "social", "email", "docs"],
        "brand_voice": "modern, intelligent, empowering",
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
                    "[Marketing] No runtime is available. "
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
