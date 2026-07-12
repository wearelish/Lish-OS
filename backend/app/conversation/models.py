"""Conversation domain models.

Pure Python dataclasses used internally by :class:`ConversationService`.
These are not Pydantic schemas — they live in the domain layer and are
decoupled from the HTTP request/response surface.

Classes
-------
ConversationMessage   — a single turn with role, content, and metadata.
ConversationContext   — a full session: system prompt + ordered messages.
ConversationRequest   — what a caller passes to ConversationService.chat().
ConversationResponse  — what ConversationService.chat() returns.
StreamChunk           — a single token chunk from a streaming response.
ConversationError     — structured error from a failed conversation turn.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum, auto
from typing import Any


# ── Enums ─────────────────────────────────────────────────────────────────────


class MessageRole(str, Enum):
    """Valid roles for a conversation message."""

    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"


class ConversationStatus(Enum):
    """Outcome status of a conversation turn."""

    SUCCESS = auto()
    ERROR = auto()
    TIMEOUT = auto()
    RETRIED = auto()


# ── Messages ──────────────────────────────────────────────────────────────────


@dataclass
class ConversationMessage:
    """A single message in a conversation.

    Attributes:
        role:      Who produced this message.
        content:   Text content.
        created_at: UTC timestamp.
        metadata:  Arbitrary tags (tool_call_id, token_count, etc.).
    """

    role: MessageRole
    content: str
    created_at: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, str]:
        """Serialise to ``{"role": ..., "content": ...}`` for runtime APIs."""
        return {"role": self.role.value, "content": self.content}

    @classmethod
    def system(cls, content: str, **metadata: Any) -> "ConversationMessage":
        """Convenience constructor for system messages."""
        return cls(role=MessageRole.SYSTEM, content=content, metadata=metadata)

    @classmethod
    def user(cls, content: str, **metadata: Any) -> "ConversationMessage":
        """Convenience constructor for user messages."""
        return cls(role=MessageRole.USER, content=content, metadata=metadata)

    @classmethod
    def assistant(cls, content: str, **metadata: Any) -> "ConversationMessage":
        """Convenience constructor for assistant messages."""
        return cls(role=MessageRole.ASSISTANT, content=content, metadata=metadata)


# ── Context ───────────────────────────────────────────────────────────────────


@dataclass
class ConversationContext:
    """Full context for a conversation session.

    Holds the system prompt and ordered message history for one session.
    The ConversationService uses this to build the message list passed
    to the runtime, and updates it with each assistant reply.

    Attributes:
        session_id:    Unique session identifier.
        system_prompt: The persistent system instruction.
        messages:      Ordered conversation history (user + assistant turns).
        max_history:   Maximum non-system messages to retain in context.
        metadata:      Arbitrary session-level tags.
        created_at:    When this context was created.
    """

    session_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    system_prompt: str = ""
    messages: list[ConversationMessage] = field(default_factory=list)
    max_history: int = 40
    metadata: dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )

    def add_user_message(self, content: str, **metadata: Any) -> None:
        """Append a user message and evict oldest if over limit."""
        self.messages.append(ConversationMessage.user(content, **metadata))
        self._evict()

    def add_assistant_message(self, content: str, **metadata: Any) -> None:
        """Append an assistant message and evict oldest if over limit."""
        self.messages.append(ConversationMessage.assistant(content, **metadata))
        self._evict()

    def add_message(self, role: MessageRole, content: str, **metadata: Any) -> None:
        """Append a message with an explicit role."""
        self.messages.append(
            ConversationMessage(role=role, content=content, metadata=metadata)
        )
        self._evict()

    def to_runtime_messages(self) -> list[dict[str, str]]:
        """Return the full message list as dicts for runtime consumption.

        The system prompt (if set) is always prepended at position 0.

        Returns:
            List of ``{"role": ..., "content": ...}`` dicts.
        """
        result: list[dict[str, str]] = []
        if self.system_prompt:
            result.append({"role": "system", "content": self.system_prompt})
        for msg in self.messages:
            result.append(msg.to_dict())
        return result

    def estimate_tokens(self) -> int:
        """Rough token estimate for the entire context (4 chars ≈ 1 token)."""
        total = len(self.system_prompt)
        for msg in self.messages:
            total += len(msg.content)
        return max(1, total // 4)

    def clear_history(self) -> None:
        """Remove all non-system messages."""
        self.messages = []

    def _evict(self) -> None:
        """Trim the oldest messages to stay within max_history."""
        if len(self.messages) > self.max_history:
            excess = len(self.messages) - self.max_history
            self.messages = self.messages[excess:]

    def __repr__(self) -> str:
        return (
            f"<ConversationContext "
            f"session={self.session_id!r} "
            f"messages={len(self.messages)} "
            f"tokens≈{self.estimate_tokens()}>"
        )


# ── Request / Response ────────────────────────────────────────────────────────


@dataclass
class ConversationRequest:
    """A request to ConversationService to produce one assistant reply.

    Attributes:
        message:        The user's message text.
        session_id:     Session ID for context continuity.
                        A new UUID is generated if omitted.
        model:          Model override; uses runtime default if ``None``.
        system_prompt:  Override the session system prompt for this turn.
        history:        Explicit prior turns to inject (bypasses stored context).
        temperature:    Inference temperature (0.0–2.0).
        max_tokens:     Maximum tokens in the response.
        stream:         Whether to stream the response token-by-token.
        runtime_name:   Named runtime override; uses kernel default if ``None``.
        timeout:        Per-request timeout in seconds.
        metadata:       Arbitrary caller metadata (trace IDs, etc.).
    """

    message: str
    session_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    model: str | None = None
    system_prompt: str | None = None
    history: list[dict[str, str]] | None = None
    temperature: float = 0.7
    max_tokens: int = 2048
    stream: bool = False
    runtime_name: str | None = None
    timeout: float = 120.0
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class ConversationResponse:
    """The result of a single conversation turn.

    Attributes:
        session_id:      Session ID echoed from the request.
        message:         The assistant's reply text.
        model:           The model that produced the reply.
        status:          Outcome of the turn.
        prompt_tokens:   Input token count (if reported by runtime).
        response_tokens: Output token count (if reported by runtime).
        total_tokens:    Combined token count.
        duration_ms:     Wall-clock time in milliseconds.
        error:           Error message if ``status == ERROR``.
        retries:         Number of retries that were needed.
        metadata:        Additional result metadata.
    """

    session_id: str
    message: str
    model: str = ""
    status: ConversationStatus = ConversationStatus.SUCCESS
    prompt_tokens: int = 0
    response_tokens: int = 0
    total_tokens: int = 0
    duration_ms: float = 0.0
    error: str | None = None
    retries: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def error_response(
        cls,
        session_id: str,
        error: str,
        status: ConversationStatus = ConversationStatus.ERROR,
        **metadata: Any,
    ) -> "ConversationResponse":
        """Create an error response."""
        return cls(
            session_id=session_id,
            message="",
            status=status,
            error=error,
            metadata=metadata,
        )


@dataclass
class StreamChunk:
    """A single chunk from a streaming conversation response.

    Attributes:
        session_id: Session identifier.
        delta:      The incremental text produced in this chunk.
        model:      The model producing the stream.
        done:       Whether this is the final chunk.
        metadata:   Additional chunk metadata.
    """

    session_id: str
    delta: str
    model: str = ""
    done: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)
