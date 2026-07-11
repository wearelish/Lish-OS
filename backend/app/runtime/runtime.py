"""BaseRuntime — abstract interface for all inference runtimes.

Every inference backend (Ollama, OpenAI-compatible, vLLM, etc.) must
implement this interface so the RuntimeManager and Orchestrator can
treat them interchangeably.

Design principles
-----------------
- Stateless per-call API: ``generate()`` and ``chat()`` take fully
  self-contained request objects and return typed responses.
- Explicit lifecycle: ``initialize()`` and ``shutdown()`` handle
  connection warm-up and teardown.
- Health-check contract: ``health()`` returns a structured dict that
  the Kernel aggregates into its own health report.
- No FastAPI imports — runtimes are pure async Python.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


# ── Request / Response models ─────────────────────────────────────────────────


@dataclass
class Message:
    """A single message in a chat conversation.

    Attributes:
        role:    One of ``"system"``, ``"user"``, ``"assistant"``.
        content: Text content of the message.
    """

    role: str
    content: str

    def to_dict(self) -> dict[str, str]:
        """Serialise to the ``{"role": ..., "content": ...}`` dict format."""
        return {"role": self.role, "content": self.content}


@dataclass
class GenerateRequest:
    """Single-turn text generation request.

    Attributes:
        model:   Model identifier (e.g. ``"llama3:8b"``).
        prompt:  Input prompt string.
        stream:  Stream tokens as they are generated.
        options: Backend-specific options (temperature, top_p, …).
    """

    model: str
    prompt: str
    stream: bool = False
    options: dict[str, Any] = field(default_factory=dict)


@dataclass
class GenerateResponse:
    """Result of a single-turn generation request.

    Attributes:
        model:      Model that produced the response.
        response:   Generated text.
        done:       Whether generation is complete.
        prompt_tokens:   Number of tokens in the prompt (if reported).
        response_tokens: Number of tokens in the response (if reported).
        duration_ms:     Wall-clock time in milliseconds (if reported).
        metadata:   Raw backend metadata.
    """

    model: str
    response: str
    done: bool = True
    prompt_tokens: int = 0
    response_tokens: int = 0
    duration_ms: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class ChatRequest:
    """Multi-turn chat completion request.

    Attributes:
        model:    Model identifier.
        messages: Ordered conversation history.
        stream:   Stream tokens as they are generated.
        options:  Backend-specific options.
    """

    model: str
    messages: list[Message]
    stream: bool = False
    options: dict[str, Any] = field(default_factory=dict)


@dataclass
class ChatResponse:
    """Result of a multi-turn chat request.

    Attributes:
        model:           Model that produced the response.
        message:         The assistant reply message.
        done:            Whether generation is complete.
        prompt_tokens:   Input token count (if reported).
        response_tokens: Output token count (if reported).
        duration_ms:     Wall-clock time in milliseconds (if reported).
        metadata:        Raw backend metadata.
    """

    model: str
    message: Message
    done: bool = True
    prompt_tokens: int = 0
    response_tokens: int = 0
    duration_ms: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)


# ── Abstract base ─────────────────────────────────────────────────────────────


class BaseRuntime(ABC):
    """Abstract base class for all inference runtimes.

    Subclass this and implement all abstract methods to add a new
    inference backend to Lish OS.

    Class attributes:
        runtime_name: Unique human-readable identifier (e.g. ``"ollama"``).
        runtime_version: Version string of the runtime adapter.
    """

    runtime_name: str = ""
    runtime_version: str = "0.0.0"

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    @abstractmethod
    async def initialize(self) -> None:
        """Warm up the runtime.

        Called once by RuntimeManager when the Kernel starts.
        Implementations should establish connections, verify reachability,
        and pre-load any required resources.

        Raises:
            RuntimeError: If the runtime cannot be initialised.
        """
        ...

    @abstractmethod
    async def shutdown(self) -> None:
        """Release all runtime resources.

        Called once by RuntimeManager during Kernel shutdown.
        Implementations should close HTTP clients, flush buffers, etc.
        """
        ...

    # ── Inference ─────────────────────────────────────────────────────────────

    @abstractmethod
    async def generate(self, request: GenerateRequest) -> GenerateResponse:
        """Perform single-turn text generation.

        Args:
            request: Fully specified generation request.

        Returns:
            :class:`GenerateResponse` with the model output.
        """
        ...

    @abstractmethod
    async def chat(self, request: ChatRequest) -> ChatResponse:
        """Perform multi-turn chat completion.

        Args:
            request: Chat request with conversation history.

        Returns:
            :class:`ChatResponse` with the assistant reply.
        """
        ...

    # ── Introspection ─────────────────────────────────────────────────────────

    @abstractmethod
    async def list_models(self) -> list[str]:
        """Return the model tags available on this runtime.

        Returns:
            List of model name strings (e.g. ``["llama3:8b", "mistral:7b"]``).
        """
        ...

    @abstractmethod
    async def health(self) -> dict[str, Any]:
        """Return a health-check dict for this runtime.

        The dict must include at minimum:
            ``{"status": "healthy" | "unhealthy", "runtime": self.runtime_name}``

        Returns:
            Health status dictionary.
        """
        ...

    def __repr__(self) -> str:
        return f"<{self.__class__.__name__} name={self.runtime_name!r}>"
