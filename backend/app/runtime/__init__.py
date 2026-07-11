"""Runtime package — inference backend management.

Provides a multi-runtime architecture where different LLM backends
can be registered and used interchangeably.

Sub-modules
-----------
runtime.py         BaseRuntime ABC + request/response dataclasses.
ollama_runtime.py  OllamaRuntime — httpx-based Ollama implementation.
runtime_manager.py RuntimeManager — lifecycle + dispatch for all runtimes.
client.py          Sprint 2 OllamaClient stub (preserved for compat).

Public API::

    from app.runtime import BaseRuntime, RuntimeManager, OllamaRuntime
    from app.runtime import GenerateRequest, GenerateResponse
    from app.runtime import ChatRequest, ChatResponse, Message
"""

from app.runtime.ollama_runtime import OllamaRuntime
from app.runtime.runtime import (
    BaseRuntime,
    ChatRequest,
    ChatResponse,
    GenerateRequest,
    GenerateResponse,
    Message,
)
from app.runtime.runtime_manager import RuntimeManager

__all__ = [
    "BaseRuntime",
    "OllamaRuntime",
    "RuntimeManager",
    "Message",
    "GenerateRequest",
    "GenerateResponse",
    "ChatRequest",
    "ChatResponse",
]
