"""Pydantic schemas for the Chat API endpoints.

These are the HTTP request/response shapes for /api/v1/chat/*.
All business logic lives in ConversationService; these are pure contracts.

Schemas
-------
ChatMessageSchema         — a single message in a conversation history.
ChatRequest               — POST /api/v1/chat request body.
ChatResponse              — POST /api/v1/chat response body.
ChatStreamChunkSchema     — one chunk from POST /api/v1/chat/stream.
ModelsResponse            — GET /api/v1/chat/models response body.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, field_validator

from app.schemas.base import BaseSchema


class ChatMessageSchema(BaseSchema):
    """A single message in a conversation history."""

    role: Literal["system", "user", "assistant"] = Field(
        description="Who produced this message."
    )
    content: str = Field(description="Text content of the message.")


class ChatRequest(BaseSchema):
    """Request body for POST /api/v1/chat."""

    message: str = Field(
        min_length=1,
        description="The user's message.",
    )
    session_id: str | None = Field(
        default=None,
        description=(
            "Session ID for conversation continuity. "
            "A new session is created if omitted."
        ),
    )
    model: str | None = Field(
        default=None,
        description="Model override (e.g. 'llama3:8b'). Uses default if omitted.",
    )
    system_prompt: str | None = Field(
        default=None,
        description="Override the system prompt for this turn.",
    )
    history: list[ChatMessageSchema] | None = Field(
        default=None,
        description=(
            "Explicit conversation history to inject. "
            "If provided, stored session history is ignored."
        ),
    )
    temperature: float = Field(
        default=0.7,
        ge=0.0,
        le=2.0,
        description="Inference temperature.",
    )
    max_tokens: int = Field(
        default=2048,
        ge=1,
        le=32768,
        description="Maximum tokens in the response.",
    )
    runtime_name: str | None = Field(
        default=None,
        description="Named runtime override. Uses kernel default if omitted.",
    )
    timeout: float = Field(
        default=120.0,
        gt=0.0,
        le=600.0,
        description="Request timeout in seconds.",
    )
    metadata: dict[str, Any] = Field(
        default_factory=dict,
        description="Arbitrary caller metadata.",
    )

    @field_validator("message")
    @classmethod
    def message_not_whitespace(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("message must not be blank or whitespace-only.")
        return v


class ChatResponse(BaseSchema):
    """Response body for POST /api/v1/chat."""

    session_id: str = Field(description="Session ID (echoed or newly created).")
    message: str = Field(description="The assistant's reply.")
    model: str = Field(description="The model that produced the reply.")
    status: str = Field(
        description="Outcome: 'success', 'error', 'timeout', 'retried'."
    )
    prompt_tokens: int = Field(default=0, description="Input token count.")
    response_tokens: int = Field(default=0, description="Output token count.")
    total_tokens: int = Field(default=0, description="Combined token count.")
    duration_ms: float = Field(default=0.0, description="Wall-clock time in ms.")
    error: str | None = Field(
        default=None, description="Error message if status is 'error'."
    )
    retries: int = Field(default=0, description="Number of retries performed.")
    metadata: dict[str, Any] = Field(default_factory=dict)


class ChatStreamChunkSchema(BaseSchema):
    """A single chunk from POST /api/v1/chat/stream (Server-Sent Events)."""

    session_id: str = Field(description="Session ID.")
    delta: str = Field(description="Incremental text produced in this chunk.")
    model: str = Field(default="", description="Model producing the stream.")
    done: bool = Field(description="Whether this is the final chunk.")
    metadata: dict[str, Any] = Field(default_factory=dict)


class ModelsResponse(BaseSchema):
    """Response body for GET /api/v1/chat/models."""

    models: list[str] = Field(description="Available model tags.")
    default_model: str = Field(description="The currently configured default model.")
    runtime: str | None = Field(
        default=None,
        description="Runtime that provided the model list.",
    )
    total: int = Field(description="Total number of available models.")
