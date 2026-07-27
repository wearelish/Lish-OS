"""Memory / Knowledge API — /api/v1/memory

Routes
------
POST   /api/v1/memory/store                  — persist a memory record
POST   /api/v1/memory/search                 — semantic + keyword search
GET    /api/v1/memory                        — list recent memories
GET    /api/v1/memory/stats                  — count per memory type
GET    /api/v1/memory/repository/{repo_id}   — all memories for a repository
GET    /api/v1/memory/{memory_id}            — single record
DELETE /api/v1/memory/{memory_id}            — delete a record
POST   /api/v1/memory/consolidate            — merge duplicates + purge obsoletes

The module-level KnowledgeEngine singleton uses a file-based SQLite DB in
production and an in-memory DB in tests (inject via override_engine).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, status

from app.core.logging import get_logger
from app.knowledge.engine import KnowledgeEngine
from app.knowledge.store import MemoryRecord, MemoryType
from app.schemas.knowledge import (
    MemoryListItemSchema,
    MemoryRecordSchema,
    MemorySearchResultSchema,
    MemoryStatsSchema,
    MemoryTypeSchema,
    SearchMemoryRequest,
    SearchMemoryResponse,
    StoreMemoryRequest,
    StoreMemoryResponse,
)

router = APIRouter(prefix="/memory", tags=["memory"])
logger = get_logger(__name__)

# ── Engine singleton (overrideable for tests) ─────────────────────────────────

_engine: KnowledgeEngine | None = None


def get_engine() -> KnowledgeEngine:
    """Return the module-level KnowledgeEngine, initialising on first call."""
    global _engine
    if _engine is None:
        _engine = KnowledgeEngine()
    return _engine


def override_engine(engine: KnowledgeEngine) -> None:
    """Replace the engine — used in tests to inject an in-memory instance."""
    global _engine
    _engine = engine


# ── Helpers ───────────────────────────────────────────────────────────────────

def _to_list_item(record: MemoryRecord) -> MemoryListItemSchema:
    return MemoryListItemSchema.model_validate(record.to_dict())


def _to_full_schema(record: MemoryRecord) -> MemoryRecordSchema:
    return MemoryRecordSchema.model_validate(record.to_dict())


def _request_to_record(body: StoreMemoryRequest) -> MemoryRecord:
    try:
        mem_type = MemoryType(body.type.value)
    except ValueError:
        mem_type = MemoryType.KNOWLEDGE
    return MemoryRecord(
        type             = mem_type,
        title            = body.title,
        summary          = body.summary,
        content          = body.content,
        importance_score = body.importance_score,
        tags             = body.tags,
        source           = body.source or "api",
        repository_id    = body.repository_id,
        metadata         = body.metadata,
    )


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.post(
    "/store",
    response_model=StoreMemoryResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Store a memory record",
)
async def store_memory(body: StoreMemoryRequest) -> StoreMemoryResponse:
    """Persist a new memory record and index it for search."""
    record = _request_to_record(body)
    saved  = await get_engine().store(record)
    logger.info(
        "memory stored via API",
        memory_id=saved.memory_id,
        type=saved.type,
        title=saved.title[:60],
    )
    return StoreMemoryResponse(
        memory_id  = saved.memory_id,
        type       = MemoryTypeSchema(saved.type.value),
        title      = saved.title,
        created_at = saved.created_at,
    )


@router.post(
    "/search",
    response_model=SearchMemoryResponse,
    summary="Search memories",
)
async def search_memories(body: SearchMemoryRequest) -> SearchMemoryResponse:
    """Semantic + keyword search over stored memories.

    Combines FTS5 full-text search with TF-IDF cosine similarity.
    Results are ranked by relevance × importance × recency.
    """
    results = await get_engine().search(
        body.query,
        repository_id = body.repository_id,
        limit         = body.limit,
        min_score     = body.min_score,
        memory_type   = body.memory_type,
    )
    return SearchMemoryResponse(
        query   = body.query,
        results = [
            MemorySearchResultSchema(record=_to_list_item(r), score=round(s, 4))
            for r, s in results
        ],
        total = len(results),
    )


@router.get(
    "",
    response_model=list[MemoryListItemSchema],
    summary="List recent memories",
)
async def list_memories(
    limit:         int  = 20,
    offset:        int  = 0,
    memory_type:   str | None = None,
    repository_id: str | None = None,
) -> list[MemoryListItemSchema]:
    """Return memories in reverse-chronological order with optional filters."""
    records = await get_engine().list_all(
        memory_type   = memory_type,
        repository_id = repository_id,
        limit         = limit,
        offset        = offset,
    )
    return [_to_list_item(r) for r in records]


@router.get(
    "/stats",
    response_model=MemoryStatsSchema,
    summary="Memory statistics",
)
async def memory_stats() -> MemoryStatsSchema:
    """Return total memory count and breakdown by type."""
    total = await get_engine().count()
    by_type: dict[str, int] = {}
    for mt in MemoryType:
        by_type[mt.value] = await get_engine().count(memory_type=mt)

    # Count memories created in the last 24h (approximate via recent())
    recent = await get_engine().recent(limit=200)
    from datetime import datetime, timezone, timedelta
    cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
    recent_count = sum(
        1 for r in recent
        if datetime.fromisoformat(r.created_at) > cutoff
    )

    return MemoryStatsSchema(
        total        = total,
        by_type      = by_type,
        recent_count = recent_count,
    )


@router.get(
    "/repository/{repository_id}",
    response_model=list[MemoryListItemSchema],
    summary="Get all memories for a repository",
)
async def get_repository_memories(
    repository_id: str,
    limit: int = 50,
) -> list[MemoryListItemSchema]:
    """Return all memories scoped to a specific repository analysis ID."""
    records = await get_engine().repository_memories(
        repository_id, limit=limit
    )
    return [_to_list_item(r) for r in records]


@router.get(
    "/{memory_id}",
    response_model=MemoryRecordSchema,
    summary="Get a single memory record",
)
async def get_memory(memory_id: str) -> MemoryRecordSchema:
    """Return the full memory record for *memory_id*."""
    record = await get_engine().get(memory_id)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Memory '{memory_id}' not found.",
        )
    return _to_full_schema(record)


@router.delete(
    "/{memory_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
    summary="Delete a memory record",
)
async def delete_memory(memory_id: str) -> None:
    """Permanently delete a memory record and remove it from the index."""
    deleted = await get_engine().delete(memory_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Memory '{memory_id}' not found.",
        )
    logger.info("memory deleted via API", memory_id=memory_id)


@router.post(
    "/consolidate",
    summary="Merge duplicates and purge obsolete memories",
)
async def consolidate_memories(
    max_age_days:   int   = 90,
    min_importance: float = 0.3,
) -> dict[str, int]:
    """Run memory consolidation: merge duplicates and delete old low-importance records.

    Returns counts of merged and deleted memories.
    """
    result = await get_engine().consolidate(
        max_age_days   = max_age_days,
        min_importance = min_importance,
    )
    logger.info("memory consolidation triggered via API", **result)
    return result
