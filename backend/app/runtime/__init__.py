"""Runtime package — AI model execution and Ollama integration (future).

Sprint 2 provides the client interface and request/response types.
Actual inference calls will be implemented in Sprint 3 when the AI
runtime integration is built.

Public API::

    from app.runtime import OllamaClient, GenerateRequest, GenerateResponse

    client = OllamaClient()
    # Sprint 3: response = await client.generate(GenerateRequest(...))
"""

from app.runtime.client import GenerateRequest, GenerateResponse, OllamaClient

__all__ = ["GenerateRequest", "GenerateResponse", "OllamaClient"]
