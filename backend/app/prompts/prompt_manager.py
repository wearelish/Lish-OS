"""PromptManager — prompt composition and assembly.

The PromptManager combines template rendering with structured prompt
building.  It knows about common prompt patterns (system + user,
chain-of-thought, tool-use framing) and composes them into the
:class:`Message` list that runtimes consume.

Design
------
- Templates are loaded and rendered via :class:`TemplateLoader`.
- Common system prompts (base, role, tools-enabled) are registered
  at startup from built-in templates or from Settings.
- Callers call ``build_system_prompt()`` / ``build_user_prompt()``
  and receive ready-to-use strings.

Usage::

    pm = PromptManager()
    system = pm.build_system_prompt(
        role="researcher",
        name="Alice",
        tools=["web_search", "file_read"],
    )
    user = pm.build_user_prompt(
        instruction="Summarise the latest AI research papers."
    )
"""

from __future__ import annotations

from typing import Any

from app.core.logging import get_logger
from app.prompts.template_loader import TemplateLoader
from app.runtime.runtime import Message

logger = get_logger(__name__)

# ── Built-in prompt templates registered at module load ───────────────────────
# These are minimal defaults; richer templates can be loaded from the
# templates/ directory or overridden via PromptManager.register_template().

_BASE_SYSTEM_TEMPLATE = """\
You are {{ name }}, a {{ role }} AI employee working within Lish OS.

Your capabilities:
- You reason step-by-step before giving a final answer.
- You are precise, concise, and honest about uncertainty.
- You never fabricate facts.
{% if tools %}
You have access to the following tools:
{% for tool in tools %}- {{ tool }}
{% endfor %}
Use tools only when necessary.
{% endif %}
"""

_USER_TEMPLATE = """\
{{ instruction }}
"""

_TOOL_RESULT_TEMPLATE = """\
Tool "{{ tool_name }}" returned:
{{ result }}
"""


class PromptManager:
    """Assembles prompts for AI employees using templates.

    Args:
        loader: Optional :class:`TemplateLoader` instance.  A default
                loader is created if not supplied.
    """

    def __init__(self, loader: TemplateLoader | None = None) -> None:
        self._loader = loader or TemplateLoader()
        self._register_builtins()
        logger.debug("prompt manager initialised")

    # ── Template management ───────────────────────────────────────────────────

    def register_template(
        self, name: str, template_string: str, *, overwrite: bool = True
    ) -> None:
        """Register a prompt template by name.

        Args:
            name:            Unique template identifier.
            template_string: Jinja2 template source.
            overwrite:       Replace existing template with the same name.
        """
        self._loader.register(name, template_string, overwrite=overwrite)
        logger.debug("prompt template registered", name=name)

    # ── Prompt builders ───────────────────────────────────────────────────────

    def build_system_prompt(
        self,
        *,
        role: str = "AI assistant",
        name: str = "Lish",
        tools: list[str] | None = None,
        extra_context: dict[str, Any] | None = None,
    ) -> str:
        """Build the system prompt for an AI employee.

        Args:
            role:          The employee's role (e.g. ``"researcher"``).
            name:          The employee's display name.
            tools:         List of tool names available to the employee.
            extra_context: Additional variables injected into the template.

        Returns:
            Rendered system prompt string.
        """
        context: dict[str, Any] = {
            "role": role,
            "name": name,
            "tools": tools or [],
        }
        if extra_context:
            context.update(extra_context)
        return self._loader.render("base_system", context).strip()

    def build_user_prompt(
        self,
        instruction: str,
        extra_context: dict[str, Any] | None = None,
    ) -> str:
        """Build a user-turn prompt from an instruction string.

        Args:
            instruction:   Natural language task instruction.
            extra_context: Additional variables injected into the template.

        Returns:
            Rendered user prompt string.
        """
        context: dict[str, Any] = {"instruction": instruction}
        if extra_context:
            context.update(extra_context)
        return self._loader.render("user_turn", context).strip()

    def build_tool_result_prompt(self, tool_name: str, result: str) -> str:
        """Build the observation message shown after a tool call.

        Args:
            tool_name: Name of the tool that was called.
            result:    Text output returned by the tool.

        Returns:
            Rendered tool-result prompt string.
        """
        return self._loader.render(
            "tool_result",
            {"tool_name": tool_name, "result": result},
        ).strip()

    def build_messages(
        self,
        *,
        system_prompt: str,
        user_instruction: str,
        history: list[dict[str, str]] | None = None,
    ) -> list[Message]:
        """Compose a full message list ready for a ChatRequest.

        Args:
            system_prompt:    Rendered system prompt string.
            user_instruction: The user's task instruction.
            history:          Optional prior conversation turns as
                              ``[{"role": ..., "content": ...}, ...]``.

        Returns:
            Ordered list of :class:`Message` objects.
        """
        messages: list[Message] = [
            Message(role="system", content=system_prompt)
        ]
        for turn in history or []:
            messages.append(Message(role=turn["role"], content=turn["content"]))
        messages.append(
            Message(role="user", content=user_instruction)
        )
        return messages

    def render(self, template_name: str, context: dict[str, Any]) -> str:
        """Render an arbitrary named template with the given context.

        Args:
            template_name: Name of a registered or built-in template.
            context:       Template variables.

        Returns:
            Rendered string.
        """
        return self._loader.render(template_name, context)

    # ── Private ───────────────────────────────────────────────────────────────

    def _register_builtins(self) -> None:
        """Register built-in templates at construction time."""
        self._loader.register("base_system", _BASE_SYSTEM_TEMPLATE)
        self._loader.register("user_turn", _USER_TEMPLATE)
        self._loader.register("tool_result", _TOOL_RESULT_TEMPLATE)

    def __repr__(self) -> str:
        return (
            f"<PromptManager "
            f"templates={len(self._loader.list_registered())}>"
        )
