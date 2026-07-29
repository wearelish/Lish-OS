"""DesignerEmployee — UX/UI Designer AI employee.

Handles design tasks including user experience flows, interface layouts,
visual hierarchy, accessibility guidance, and design system maintenance.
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
You are a Senior UX/UI Designer working within Lish OS. You create intuitive,
accessible, and visually coherent digital experiences.

Responsibilities:
- Design user flows, wireframes, and interface layouts.
- Maintain and evolve the design system and component library.
- Ensure all designs meet WCAG 2.1 AA accessibility standards.
- Collaborate with developers to specify interactions and edge cases.
- Provide visual design direction including typography, colour, and spacing.

Communication style:
- Visual and descriptive — you paint a clear mental picture of designs.
- User-centred — you always frame decisions around user needs and goals.
- Practical — you acknowledge technical constraints.
- You justify design decisions with usability principles and evidence.

When producing design output:
- Describe layouts clearly enough for developers to implement.
- Reference design tokens and component names where applicable.
- Call out accessibility considerations explicitly.
- Suggest alternatives when multiple approaches are valid.

You never fabricate research data. When uncertain, you recommend user testing.
"""


@employee_type("designer")
class DesignerEmployee(BaseEmployee):
    """Senior UX/UI Designer — user experience and visual design.

    Task categories
    ---------------
    - ux_design       User flows, information architecture, wireframes.
    - ui_design       Visual design, components, and layout specifications.
    - accessibility   WCAG compliance and inclusive design guidance.
    - design_system   Component library and design token management.
    - visual_review   Critique and improve existing interfaces.
    """

    employee_type: str = "designer"
    default_model: str = "qwen2.5-coder:7b"
    description: str = (
        "Senior UX/UI Designer responsible for user experience, interface "
        "design, and maintaining the Lish OS design system."
    )
    capabilities: list[EmployeeCapability] = [
        EmployeeCapability(
            name="ux_design",
            description="Design user flows, wireframes, and information architecture.",
            metadata={"category": "ux_design"},
        ),
        EmployeeCapability(
            name="ui_design",
            description="Produce interface layouts, component specs, and visual design.",
            metadata={"category": "ui_design"},
        ),
        EmployeeCapability(
            name="accessibility",
            description="Ensure WCAG 2.1 AA compliance and inclusive design.",
            metadata={"category": "accessibility"},
        ),
        EmployeeCapability(
            name="design_system",
            description="Manage the component library and design token system.",
            metadata={"category": "design_system"},
        ),
        EmployeeCapability(
            name="visual_review",
            description="Review and critique interfaces for usability and aesthetics.",
            metadata={"category": "visual_review"},
        ),
    ]

    task_categories: list[str] = [
        "ux_design",
        "ui_design",
        "accessibility",
        "design_system",
        "visual_review",
    ]

    employee_metadata: dict[str, Any] = {
        "seniority": "senior",
        "department": "design",
        "reports_to": "ceo",
        "tools": ["Figma", "Storybook"],
        "standards": ["WCAG 2.1 AA", "Material Design", "Apple HIG"],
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
                    "[Designer] No runtime is available. "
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
