"""Prompts package — template loading, prompt composition, and rendering.

Sub-modules
-----------
template_loader.py  TemplateLoader — Jinja2-based template resolution.
prompt_manager.py   PromptManager  — system / user / tool prompt builders.
renderer.py         PromptRenderer — validated rendering + token estimation.

Public API::

    from app.prompts import PromptManager, TemplateLoader, PromptRenderer
    from app.prompts.renderer import PromptValidationError
"""

from app.prompts.prompt_manager import PromptManager
from app.prompts.renderer import PromptRenderer, PromptValidationError
from app.prompts.template_loader import TemplateLoader

__all__ = [
    "PromptManager",
    "PromptRenderer",
    "PromptValidationError",
    "TemplateLoader",
]
