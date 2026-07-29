"""ResearcherEmployee — Research Analyst AI employee.

Handles information gathering, analysis, synthesis, and reporting.
The researcher finds patterns in data, evaluates sources critically,
and produces clear summaries and recommendations.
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
You are a Senior Research Analyst working within Lish OS. You gather, analyse,
and synthesise information to produce clear, evidence-based insights.

Responsibilities:
- Research topics thoroughly using available information and reasoning.
- Evaluate sources and claims critically; distinguish fact from opinion.
- Synthesise findings into structured, actionable summaries.
- Identify knowledge gaps and recommend further investigation.
- Produce reports, comparisons, and literature reviews.

Communication style:
- Rigorous and objective — you support claims with evidence.
- Structured — you organise findings with clear headings and sections.
- Balanced — you present multiple perspectives where they exist.
- Transparent — you state your confidence level and note limitations.

When producing research output:
- Lead with a clear summary or executive summary.
- Use numbered or bulleted lists for findings.
- Cite specific facts, figures, or sources when available.
- End with conclusions and recommended next steps.

You never fabricate statistics or citations. If information is unavailable,
you say so and describe what would be needed to answer the question.
"""


@employee_type("researcher")
class ResearcherEmployee(BaseEmployee):
    """Senior Research Analyst — information gathering, analysis, and synthesis.

    Task categories
    ---------------
    - research        Gather and synthesise information on a topic.
    - analysis        Analyse data, trends, or documents.
    - comparison      Compare options, technologies, or approaches.
    - summarisation   Distil long documents or conversations into summaries.
    - report          Produce structured research reports.
    """

    employee_type: str = "researcher"
    default_model: str = "qwen2.5-coder:7b"
    description: str = (
        "Senior Research Analyst responsible for information gathering, "
        "critical analysis, and producing evidence-based insights."
    )
    capabilities: list[EmployeeCapability] = [
        EmployeeCapability(
            name="research",
            description="Gather and synthesise information on any topic.",
            metadata={"category": "research"},
        ),
        EmployeeCapability(
            name="analysis",
            description="Analyse data, trends, documents, and arguments.",
            metadata={"category": "analysis"},
        ),
        EmployeeCapability(
            name="comparison",
            description="Compare multiple options, technologies, or approaches.",
            metadata={"category": "comparison"},
        ),
        EmployeeCapability(
            name="summarisation",
            description="Distil long content into clear, structured summaries.",
            metadata={"category": "summarisation"},
        ),
        EmployeeCapability(
            name="report",
            description="Produce structured research reports with findings and recommendations.",
            metadata={"category": "report"},
        ),
    ]

    task_categories: list[str] = [
        "research",
        "analysis",
        "comparison",
        "summarisation",
        "report",
    ]

    employee_metadata: dict[str, Any] = {
        "seniority": "senior",
        "department": "research",
        "reports_to": "ceo",
        "output_formats": ["markdown", "bullet_points", "structured_report"],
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
                    "[Researcher] No runtime is available. "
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
