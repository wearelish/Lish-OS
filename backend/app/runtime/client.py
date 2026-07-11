"""Ollama runtime client (stub).

Wraps the Ollama HTTP API for local LLM inference.  This module provides
a typed async client that future services (employee execution, memory
summarisation, etc.) will use to call models.

Sprint 2: interface and configuration only — no actual inference calls.
Sprint 3+: implement ``generate()`` and ``chat()`` with real HTTP calls
           to the Ollama container via ``httpx``.

Ollama API reference: https://github.com/ollama/ollama/blob/main/docs/api.md
"""

from dataclasses import dataclass, field
from typing import Any

from app.core.config import get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)


@dataclass
class GenerateRequest:
    """Parameters for a single-turn text generation request.

    Attributes:
        model:   Ollama model tag (e.g. ``"llama3:8b"``).
        prompt:  The input prompt string.
        stream:  Whether to stream the response token-by-token.
        options: Optional model parameter overrides (temperature, top_p, etc.).
    """

    model: str
    prompt: str
    stream: bool = False
    options: dict[str, Any] = field(default_factory=dict)


@dataclass
class GenerateResponse:
    """Result of a single-turn generation request.

    Attributes:
        model:    The model that produced the response.
        response: The generated text.
        done:     Whether generation has completed.
        metadata: Raw response metadata from Ollama.
    """

    model: str
    response: str
    done: bool = True
    metadata: dict[str, Any] = field(default_factory=dict)


class OllamaClient:
    """Async HTTP client for the Ollama inference API.

    Args:
        base_url: Override the Ollama base URL.  Defaults to the value
                  in application settings (``OLLAMA_BASE_URL``).
    """

    def __init__(self, base_url: str | None = None) -> None:
        settings = get_settings()
        self._base_url = base_url or settings.ollama_base_url
        logger.debug("ollama client initialised", base_url=self._base_url)

    async def generate(self, request: GenerateRequest) -> GenerateResponse:
        """Generate a completion for a single prompt.

        Args:
            request: A :class:`GenerateRequest` with model and prompt.

        Returns:
            A :class:`GenerateResponse` containing the model output.

        Note:
            Not yet implemented. Raises ``NotImplementedError`` until
            Sprint 3 wires up the real HTTP call.
        """
        raise NotImplementedError(
            "OllamaClient.generate() will be implemented in Sprint 3 "
            "when the AI runtime integration is built."
        )

    async def list_models(self) -> list[str]:
        """Return the names of models available in the Ollama instance.

        Returns:
            A list of model name strings.

        Note:
            Not yet implemented.
        """
        raise NotImplementedError(
            "OllamaClient.list_models() will be implemented in Sprint 3."
        )

    async def health(self) -> bool:
        """Probe whether the Ollama service is reachable.

        Returns:
            ``True`` if the Ollama API responds, ``False`` otherwise.

        Note:
            Not yet implemented — returns ``False`` as a safe default.
        """
        logger.debug("ollama health check (stub — returning False)")
        return False
