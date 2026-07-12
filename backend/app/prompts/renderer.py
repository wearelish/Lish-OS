"""PromptRenderer — validated prompt rendering with schema enforcement.

The PromptRenderer wraps :class:`TemplateLoader` and adds:

- Required-variable validation before rendering.
- Rendered-output validation (non-empty, length limits).
- A catalogue of named render functions for common prompt shapes.
- System-prompt support with configurable persona and instructions.

Usage::

    renderer = PromptRenderer()

    # Render a system prompt for a chat conversation
    system = renderer.render_chat_system(
        persona="a concise technical assistant",
        instructions="Always reply in plain text.",
    )

    # Render from an arbitrary registered template
    text = renderer.render("base_system", {
        "name": "Alice",
        "role": "researcher",
        "tools": ["web_search"],
    })

    # Validate that a rendered string meets minimum requirements
    renderer.validate(text, min_length=10)
"""

from __future__ import annotations

from typing import Any

from app.core.logging import get_logger
from app.prompts.template_loader import TemplateLoader

logger = get_logger(__name__)

# Hard limits for rendered prompts
_MAX_PROMPT_CHARS = 32_000  # ~8 k tokens at 4 chars/token


class PromptValidationError(ValueError):
    """Raised when a rendered prompt fails validation checks."""


class PromptRenderer:
    """Renders and validates prompt templates.

    Args:
        loader: Optional :class:`TemplateLoader`.  A default instance
                (using the built-in templates directory) is created
                if not supplied.
    """

    def __init__(self, loader: TemplateLoader | None = None) -> None:
        self._loader = loader or TemplateLoader()

    # ── Core render ───────────────────────────────────────────────────────────

    def render(
        self,
        template_name: str,
        context: dict[str, Any],
        *,
        required_vars: list[str] | None = None,
        validate: bool = True,
    ) -> str:
        """Render a named template with context and optional validation.

        Args:
            template_name: Registered or built-in template name.
            context:       Variables to inject into the template.
            required_vars: Variable names that must be present in context.
            validate:      Whether to run output validation after rendering.

        Returns:
            Rendered prompt string (stripped of leading/trailing whitespace).

        Raises:
            PromptValidationError: If required vars are missing or output is invalid.
            FileNotFoundError:     If the template cannot be found.
        """
        if required_vars:
            missing = [v for v in required_vars if v not in context]
            if missing:
                raise PromptValidationError(
                    f"Template '{template_name}' requires variables "
                    f"that are missing from context: {missing}"
                )

        rendered = self._loader.render(template_name, context).strip()

        if validate:
            self.validate(rendered)

        logger.debug(
            "prompt rendered",
            template=template_name,
            chars=len(rendered),
        )
        return rendered

    def render_string(
        self,
        template_str: str,
        context: dict[str, Any],
        *,
        validate: bool = True,
    ) -> str:
        """Render a raw Jinja2 template string with context.

        Args:
            template_str: Raw Jinja2 template source.
            context:      Variables to inject.
            validate:     Whether to run output validation.

        Returns:
            Rendered string.
        """
        rendered = self._loader.render_string(template_str, context).strip()
        if validate:
            self.validate(rendered)
        return rendered

    # ── Validation ────────────────────────────────────────────────────────────

    def validate(
        self,
        text: str,
        *,
        min_length: int = 1,
        max_length: int = _MAX_PROMPT_CHARS,
    ) -> None:
        """Validate a rendered prompt string.

        Args:
            text:       The rendered prompt to check.
            min_length: Minimum acceptable character count.
            max_length: Maximum acceptable character count.

        Raises:
            PromptValidationError: If the text fails any check.
        """
        if not text or len(text.strip()) < min_length:
            raise PromptValidationError(
                f"Rendered prompt is too short "
                f"(got {len(text.strip())} chars, minimum {min_length})."
            )
        if len(text) > max_length:
            raise PromptValidationError(
                f"Rendered prompt exceeds maximum length "
                f"(got {len(text)} chars, maximum {max_length})."
            )

    # ── Named render helpers ──────────────────────────────────────────────────

    def render_base_system(
        self,
        *,
        name: str = "Lish",
        role: str = "AI assistant",
        tools: list[str] | None = None,
        context: str = "",
    ) -> str:
        """Render the base_system template for an employee.

        Args:
            name:    Display name of the employee.
            role:    Role description.
            tools:   List of tool names the employee may use.
            context: Optional extra context text.

        Returns:
            Rendered system prompt.
        """
        return self.render(
            "base_system",
            {
                "name": name,
                "role": role,
                "tools": tools or [],
                "context": context,
            },
            required_vars=["name", "role"],
        )

    def render_chat_system(
        self,
        *,
        persona: str = "",
        instructions: str = "",
    ) -> str:
        """Render the chat_system template for a generic conversation.

        Args:
            persona:      Optional persona description.
            instructions: Optional behavioural instructions.

        Returns:
            Rendered system prompt string.
        """
        return self.render(
            "chat_system",
            {
                "persona": persona,
                "instructions": instructions,
            },
        )

    def render_user_turn(self, instruction: str) -> str:
        """Render a user-turn prompt from an instruction string.

        Args:
            instruction: The user's natural language instruction.

        Returns:
            Rendered user prompt string.
        """
        return self.render(
            "user_turn",
            {"instruction": instruction},
            required_vars=["instruction"],
        )

    def render_tool_result(self, tool_name: str, result: str) -> str:
        """Render a tool-result observation message.

        Args:
            tool_name: Name of the tool that was called.
            result:    Text output returned by the tool.

        Returns:
            Rendered observation string.
        """
        return self.render(
            "tool_result",
            {"tool_name": tool_name, "result": result},
            required_vars=["tool_name", "result"],
        )

    # ── Token estimation ──────────────────────────────────────────────────────

    @staticmethod
    def estimate_tokens(text: str) -> int:
        """Estimate the token count of a text string.

        Uses a simple heuristic of 4 characters per token, which is
        accurate to within ~20% for English text on most tokenizers.

        Args:
            text: The text to estimate.

        Returns:
            Estimated token count (minimum 1).
        """
        return max(1, len(text) // 4)

    def __repr__(self) -> str:
        return (
            f"<PromptRenderer "
            f"templates={len(self._loader.list_registered())}>"
        )
