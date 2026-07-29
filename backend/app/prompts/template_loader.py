"""TemplateLoader — Jinja2-based prompt template loading.

Loads prompt templates from:
1. The built-in templates directory (``app/prompts/templates/``).
2. An optional user-supplied directory (configured via Settings).
3. Raw strings registered at runtime.

Templates use standard Jinja2 syntax and are rendered with a provided
context dictionary.

Usage::

    loader = TemplateLoader()
    loader.register("system_base", "You are {{ name }}, a {{ role }} AI.")
    rendered = loader.render("system_base", {"name": "Alice", "role": "researcher"})
    # "You are Alice, a researcher AI."
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.core.logging import get_logger

logger = get_logger(__name__)

# Built-in templates directory relative to this file
_BUILTIN_TEMPLATES_DIR = Path(__file__).parent / "templates"


class TemplateLoader:
    """Loads and renders Jinja2 prompt templates.

    Template resolution order:
    1. In-memory registered templates (``register()``).
    2. User templates directory (if configured).
    3. Built-in templates directory.

    Args:
        user_templates_dir: Optional path to a directory of ``.j2`` files
                            that override or extend built-in templates.
    """

    def __init__(self, user_templates_dir: str | None = None) -> None:
        # In-memory raw template strings keyed by name
        self._templates: dict[str, str] = {}
        self._user_dir: Path | None = (
            Path(user_templates_dir) if user_templates_dir else None
        )
        self._jinja_env: Any = None  # lazy-initialised on first use
        logger.debug(
            "template loader created",
            user_dir=str(self._user_dir) if self._user_dir else None,
        )

    # ── Registration ──────────────────────────────────────────────────────────

    def register(
        self, name: str, template_string: str, *, overwrite: bool = True
    ) -> None:
        """Register a template from a raw string.

        Args:
            name:            Unique template identifier.
            template_string: Jinja2 template source.
            overwrite:       Replace an existing template with the same name.
        """
        if name in self._templates and not overwrite:
            raise ValueError(
                f"Template '{name}' is already registered. "
                "Pass overwrite=True to replace it."
            )
        self._templates[name] = template_string
        logger.debug("template registered", name=name)

    # ── Loading ───────────────────────────────────────────────────────────────

    def load(self, name: str) -> str:
        """Load a template source string by name.

        Searches in-memory first, then user dir, then built-in dir.

        Args:
            name: Template name (without ``.j2`` extension for file-based).

        Returns:
            Raw Jinja2 template string.

        Raises:
            FileNotFoundError: If the template cannot be found anywhere.
        """
        # 1. In-memory
        if name in self._templates:
            return self._templates[name]

        # 2. User directory
        if self._user_dir:
            candidate = self._user_dir / f"{name}.j2"
            if candidate.is_file():
                text = candidate.read_text(encoding="utf-8")
                logger.debug(
                    "template loaded from user dir", name=name, path=str(candidate)
                )
                return text

        # 3. Built-in directory
        builtin = _BUILTIN_TEMPLATES_DIR / f"{name}.j2"
        if builtin.is_file():
            text = builtin.read_text(encoding="utf-8")
            logger.debug("template loaded from builtin dir", name=name)
            return text

        raise FileNotFoundError(
            f"Prompt template '{name}' not found. "
            f"Searched: in-memory, "
            f"{self._user_dir or '(no user dir)'}, "
            f"{_BUILTIN_TEMPLATES_DIR}"
        )

    # ── Rendering ─────────────────────────────────────────────────────────────

    def render(self, name: str, context: dict[str, Any] | None = None) -> str:
        """Load and render a template with the given context.

        Args:
            name:    Template name.
            context: Variables to inject into the template.

        Returns:
            Rendered string with all Jinja2 expressions resolved.

        Raises:
            FileNotFoundError: If the template cannot be found.
            RuntimeError:      If Jinja2 is not installed.
        """
        template_str = self.load(name)
        return self.render_string(template_str, context or {})

    def render_string(self, template_str: str, context: dict[str, Any]) -> str:
        """Render a raw Jinja2 template string with the given context.

        Args:
            template_str: Raw Jinja2 template source.
            context:      Variables to inject.

        Returns:
            Rendered string.

        Raises:
            RuntimeError: If Jinja2 is not installed.
        """
        try:
            from jinja2 import BaseLoader, Environment, StrictUndefined

            env = Environment(
                loader=BaseLoader(),
                undefined=StrictUndefined,
                autoescape=False,
            )
            tmpl = env.from_string(template_str)
            return tmpl.render(**context)
        except ImportError:
            raise RuntimeError(
                "Jinja2 is required for prompt rendering. "
                "Add 'jinja2' to requirements.txt."
            )

    # ── Introspection ─────────────────────────────────────────────────────────

    def list_registered(self) -> list[str]:
        """Return names of all in-memory registered templates."""
        return sorted(self._templates)

    def list_builtin(self) -> list[str]:
        """Return names of all built-in file-based templates."""
        if not _BUILTIN_TEMPLATES_DIR.is_dir():
            return []
        return sorted(p.stem for p in _BUILTIN_TEMPLATES_DIR.glob("*.j2"))

    def __repr__(self) -> str:
        return (
            f"<TemplateLoader "
            f"registered={len(self._templates)} "
            f"user_dir={self._user_dir}>"
        )
