"""Prompts package — template loading and prompt composition.

Sub-modules
-----------
template_loader.py  TemplateLoader — Jinja2-based template resolution.
prompt_manager.py   PromptManager — system / user / tool prompt builders.

Public API::

    from app.prompts import PromptManager, TemplateLoader
"""

from app.prompts.prompt_manager import PromptManager
from app.prompts.template_loader import TemplateLoader

__all__ = ["PromptManager", "TemplateLoader"]
