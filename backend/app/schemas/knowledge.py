"""Pydantic schemas for the Memory / Knowledge API.

These are the HTTP-facing data shapes for the /api/v1/memory endpoints.
Business logic lives in app/knowledge/; these are pure serialisation contracts.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import ConfigDict, Field

from app.schemas.base import BaseSchema


# ── Enums ─────────────────────────────────────────────────────────────────────

class MemoryTypeSchema(str, Enum):
    CONVERSATION = "conversation"
    REPOSITORY   = "repository"
    KNOWLEDGE    = "knowledge"
    DECISION     = "decision"
    TASK         = "task"
    TOOL_USAGE   = "tool_usage"
    ERROR        = "error"


# ── Shared record schema ──────────────────────────────────────────────────────

class MemoryRecordSchema(BaseSchema):
    """Full memory record returned from GET /memory/{id}."""

    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
        str_strip_whitespace=True,
        extra="ignore",
    )

    memory_id:        str                = Field(description="UUID primary key.")
    type:             MemoryTypeSchema   = Field(description="Memory category.")
    title:            str                = Field(description="Short human-readable title.")
    summary:          str                = Field(description="One-paragraph summary.")
    content:          str                = Field(description="Full content.")
    importance_score: float              = Field(default=0.5, ge=0.0, le=1.0)
    tags:             list[str]          = Field(default_factory=list)
    source:           str                = Field(default="")
    repository_id:    str                = Field(default="",
                                                  description="Linked repository analysis ID.")
    created_at:       str                = Field(description="ISO-8601 UTC timestamp.")
    updated_at:       str                = Field(description="ISO-8601 UTC timestamp.")
    metadata:         dict[str, Any]     = Field(default_factory=dict)


class MemoryListItemSchema(BaseSchema):
    """Compact record for list views."""

    model_config = ConfigDict(extra="ignore")

    memory_id:        str              = Field()
    type:             MemoryTypeSchema = Field()
    title:            str              = Field()
    summary:          str              = Field()
    importance_score: float            = Field()
    tags:             list[str]        = Field(default_factory=list)
    repository_id:    str              = Field(default="")
    created_at:       str              = Field()
    updated_at:       str              = Field()
    source:           str              = Field(default="")


class MemorySearchResultSchema(BaseSchema):
    """A single search result with relevance score."""

    record: MemoryListItemSchema = Field()
    score:  float                = Field(description="Final ranked relevance score.")


# ── Request schemas ───────────────────────────────────────────────────────────

class StoreMemoryRequest(BaseSchema):
    """Request body for POST /memory/store."""

    type:             MemoryTypeSchema  = Field(default=MemoryTypeSchema.KNOWLEDGE)
    title:            str               = Field(min_length=1, description="Short title.")
    summary:          str               = Field(min_length=1)
    content:          str               = Field(default="")
    importance_score: float             = Field(default=0.5, ge=0.0, le=1.0)
    tags:             list[str]         = Field(default_factory=list)
    source:           str               = Field(default="api")
    repository_id:    str               = Field(default="")
    metadata:         dict[str, Any]    = Field(default_factory=dict)


class SearchMemoryRequest(BaseSchema):
    """Request body for POST /memory/search."""

    query:         str       = Field(min_length=1, description="Search query.")
    repository_id: str | None = Field(default=None,
                                       description="Restrict to repository.")
    memory_type:   str | None = Field(default=None,
                                       description="Filter by memory type.")
    limit:         int        = Field(default=10, ge=1, le=100)
    min_score:     float      = Field(default=0.0, ge=0.0, le=1.0)


# ── Response schemas ──────────────────────────────────────────────────────────

class SearchMemoryResponse(BaseSchema):
    """Response for POST /memory/search."""

    query:   str                        = Field()
    results: list[MemorySearchResultSchema] = Field()
    total:   int                        = Field()


class StoreMemoryResponse(BaseSchema):
    """Response for POST /memory/store."""

    memory_id:  str             = Field()
    type:       MemoryTypeSchema = Field()
    title:      str             = Field()
    created_at: str             = Field()


class MemoryStatsSchema(BaseSchema):
    """Memory statistics returned from GET /memory/stats."""

    total:        int              = Field(description="Total memory count.")
    by_type:      dict[str, int]   = Field(description="Count per memory type.")
    recent_count: int              = Field(description="Memories created in last 24h.")
