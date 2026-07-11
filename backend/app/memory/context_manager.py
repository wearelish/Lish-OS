"""ContextManager — per-session conversation context window.

The ContextManager maintains a sliding window of messages for a single
session so that AI employees always have the most recent conversation
history without exceeding model token limits.

Responsibilities
----------------
- Track ordered message history per session.
- Enforce a configurable window size (max messages).
- Estimate token count and trim when a token budget is exceeded.
- Serialise the window into the format expected by runtime chat APIs.
- Persist the window to a MemoryProvider for cross-request continuity.

Design
------
The ContextManager is instantiated once per session (not per-process).
It is owned by the Orchestrator during task execution and discarded
when the session ends.

Usage::

    ctx = ContextManager(session_id="sess-123", max_messages=20)
    ctx.add_user_message("Summarise this document: ...")
    ctx.add_assistant_message("Here is the summary: ...")
    messages = ctx.get_messages()   # ready for ChatRequest.messages
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from app.core.logging import get_logger
from app.runtime.runtime import Message

logger = get_logger(__name__)

# Default context window limits
DEFAULT_MAX_MESSAGES = 40
DEFAULT_MAX_TOKENS = 8_000   # conservative budget; override per-model


@dataclass
class ContextMessage:
    """A message in the context window with metadata.

    Attributes:
        role:       ``"system"``, ``"user"``, or ``"assistant"``.
        content:    Text content of the message.
        token_estimate: Rough token count (content length / 4).
        created_at: UTC timestamp when added.
        metadata:   Arbitrary tags (tool_call_id, etc.).
    """

    role: str
    content: str
    token_estimate: int = 0
    created_at: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.token_estimate == 0:
            # ~4 chars per token — sufficient for windowing decisions
            self.token_estimate = max(1, len(self.content) // 4)

    def to_message(self) -> Message:
        """Convert to a runtime :class:`Message` for inference calls."""
        return Message(role=self.role, content=self.content)


class ContextManager:
    """Manages a sliding conversation context window for one session.

    Args:
        session_id:   Unique session identifier (used as memory namespace).
        max_messages: Hard cap on number of messages retained.
        max_tokens:   Soft token budget; oldest messages are evicted first.
        system_prompt: Optional persistent system instruction prepended to
                        every context snapshot.
    """

    def __init__(
        self,
        session_id: str,
        max_messages: int = DEFAULT_MAX_MESSAGES,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        system_prompt: str = "",
    ) -> None:
        self.session_id = session_id
        self._max_messages = max_messages
        self._max_tokens = max_tokens
        self._system_prompt = system_prompt
        self._messages: list[ContextMessage] = []

        if system_prompt:
            self._messages.append(
                ContextMessage(role="system", content=system_prompt)
            )

        logger.debug(
            "context manager created",
            session_id=session_id,
            max_messages=max_messages,
            max_tokens=max_tokens,
        )

    # ── Message ingestion ─────────────────────────────────────────────────────

    def add_system_message(self, content: str, **metadata: Any) -> None:
        """Add or replace the system-level instruction.

        Only one system message is retained; calling this again replaces it.

        Args:
            content:   System prompt text.
            **metadata: Optional metadata tags.
        """
        self._messages = [m for m in self._messages if m.role != "system"]
        self._messages.insert(
            0,
            ContextMessage(role="system", content=content, metadata=metadata),
        )

    def add_user_message(self, content: str, **metadata: Any) -> None:
        """Append a user message to the context.

        Args:
            content:   The user's message text.
            **metadata: Optional metadata tags.
        """
        self._append(ContextMessage(role="user", content=content, metadata=metadata))

    def add_assistant_message(self, content: str, **metadata: Any) -> None:
        """Append an assistant response to the context.

        Args:
            content:   The assistant's response text.
            **metadata: Optional metadata tags.
        """
        self._append(
            ContextMessage(role="assistant", content=content, metadata=metadata)
        )

    def add_message(self, role: str, content: str, **metadata: Any) -> None:
        """Append a message with an explicit role.

        Args:
            role:      One of ``"system"``, ``"user"``, ``"assistant"``.
            content:   Message text.
            **metadata: Optional metadata tags.
        """
        if role == "system":
            self.add_system_message(content, **metadata)
        else:
            self._append(
                ContextMessage(role=role, content=content, metadata=metadata)
            )

    # ── Retrieval ─────────────────────────────────────────────────────────────

    def get_messages(self) -> list[Message]:
        """Return the current context as a list of runtime :class:`Message` objects.

        The system prompt (if any) is always included at position 0.
        Non-system messages are trimmed to fit within ``max_messages``
        and ``max_tokens``.

        Returns:
            Ordered list of :class:`Message` objects ready for a ChatRequest.
        """
        system = [m for m in self._messages if m.role == "system"]
        others = [m for m in self._messages if m.role != "system"]
        trimmed = self._trim(others)
        return [m.to_message() for m in system + trimmed]

    def get_context_messages(self) -> list[ContextMessage]:
        """Return the raw :class:`ContextMessage` objects (includes metadata)."""
        return list(self._messages)

    def token_count(self) -> int:
        """Return the total estimated token count of the current window."""
        return sum(m.token_estimate for m in self._messages)

    def message_count(self) -> int:
        """Return the total number of messages in the window."""
        return len(self._messages)

    def clear(self) -> None:
        """Remove all messages (except the system prompt if set)."""
        if self._system_prompt:
            self._messages = [
                ContextMessage(role="system", content=self._system_prompt)
            ]
        else:
            self._messages = []
        logger.debug("context cleared", session_id=self.session_id)

    # ── Serialisation ─────────────────────────────────────────────────────────

    def to_dict(self) -> dict[str, Any]:
        """Serialise the context for persistence in a MemoryProvider.

        Returns:
            A JSON-serialisable dictionary.
        """
        return {
            "session_id": self.session_id,
            "max_messages": self._max_messages,
            "max_tokens": self._max_tokens,
            "system_prompt": self._system_prompt,
            "messages": [
                {
                    "role": m.role,
                    "content": m.content,
                    "token_estimate": m.token_estimate,
                    "created_at": m.created_at.isoformat(),
                    "metadata": m.metadata,
                }
                for m in self._messages
            ],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ContextManager":
        """Reconstruct a ContextManager from a persisted dictionary.

        Args:
            data: Output of :meth:`to_dict`.

        Returns:
            A reconstructed :class:`ContextManager`.
        """
        ctx = cls(
            session_id=data["session_id"],
            max_messages=data.get("max_messages", DEFAULT_MAX_MESSAGES),
            max_tokens=data.get("max_tokens", DEFAULT_MAX_TOKENS),
            system_prompt=data.get("system_prompt", ""),
        )
        ctx._messages = []  # clear the auto-added system message
        for m in data.get("messages", []):
            ctx._messages.append(
                ContextMessage(
                    role=m["role"],
                    content=m["content"],
                    token_estimate=m.get("token_estimate", 0),
                    created_at=datetime.fromisoformat(m["created_at"]),
                    metadata=m.get("metadata", {}),
                )
            )
        return ctx

    # ── Private helpers ───────────────────────────────────────────────────────

    def _append(self, message: ContextMessage) -> None:
        """Add a message and evict oldest if limits are exceeded."""
        self._messages.append(message)

        non_system = [m for m in self._messages if m.role != "system"]
        if len(non_system) > self._max_messages:
            # Evict the oldest non-system message
            for i, m in enumerate(self._messages):
                if m.role != "system":
                    del self._messages[i]
                    logger.debug(
                        "context message evicted (max_messages)",
                        session_id=self.session_id,
                    )
                    break

    def _trim(self, messages: list[ContextMessage]) -> list[ContextMessage]:
        """Return messages trimmed from the front to fit within max_tokens."""
        total = sum(m.token_estimate for m in messages)
        while total > self._max_tokens and len(messages) > 1:
            removed = messages.pop(0)
            total -= removed.token_estimate
        return messages

    def __repr__(self) -> str:
        return (
            f"<ContextManager session={self.session_id!r} "
            f"messages={len(self._messages)} "
            f"tokens≈{self.token_count()}>"
        )
