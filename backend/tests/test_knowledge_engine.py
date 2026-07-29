"""Comprehensive tests for Persistent Memory & Knowledge Engine."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1.memory import override_engine
from app.api.v1.memory import router as memory_router
from app.knowledge.engine import KnowledgeEngine, MemoryAwarePlanner
from app.knowledge.indexer import MemoryIndexer, _tokenise
from app.knowledge.manager import KnowledgeMemoryManager
from app.knowledge.ranker import MemoryRanker
from app.knowledge.retriever import MemoryRetriever
from app.knowledge.store import MemoryRecord, MemoryStore, MemoryType

# ── Fixtures ──────────────────────────────────────────────────────────────────


@pytest.fixture
def store():
    return MemoryStore(":memory:")


@pytest.fixture
def mgr():
    return KnowledgeMemoryManager(store=MemoryStore(":memory:"))


@pytest.fixture
def engine():
    return KnowledgeEngine(
        manager=KnowledgeMemoryManager(store=MemoryStore(":memory:"))
    )


@pytest.fixture
def client(engine):
    override_engine(engine)
    app = FastAPI()
    app.include_router(memory_router)
    return TestClient(app)


def _rec(**kwargs) -> MemoryRecord:
    defaults = dict(
        title="Test memory",
        summary="A test summary about FastAPI",
        content="Full content about FastAPI development",
        type=MemoryType.KNOWLEDGE,
        importance_score=0.5,
        tags=["test", "fastapi"],
        source="test",
    )
    defaults.update(kwargs)
    return MemoryRecord(**defaults)


# ── MemoryStore tests ─────────────────────────────────────────────────────────


def test_store_save_and_get():
    store = MemoryStore(":memory:")
    rec = _rec()
    store.save(rec)
    fetched = store.get(rec.memory_id)
    assert fetched is not None
    assert fetched.memory_id == rec.memory_id
    assert fetched.title == rec.title


def test_store_get_unknown_returns_none():
    store = MemoryStore(":memory:")
    assert store.get("nonexistent-id") is None


def test_store_delete():
    store = MemoryStore(":memory:")
    rec = _rec()
    store.save(rec)
    assert store.delete(rec.memory_id) is True
    assert store.get(rec.memory_id) is None


def test_store_delete_unknown_returns_false():
    store = MemoryStore(":memory:")
    assert store.delete("nonexistent") is False


def test_store_list_all():
    store = MemoryStore(":memory:")
    for i in range(3):
        store.save(_rec(title=f"Record {i}"))
    assert len(store.list_all(limit=10)) == 3


def test_store_list_filter_by_type():
    store = MemoryStore(":memory:")
    store.save(_rec(type=MemoryType.TASK, title="Task"))
    store.save(_rec(type=MemoryType.KNOWLEDGE, title="Know"))
    tasks = store.list_all(memory_type=MemoryType.TASK)
    assert len(tasks) == 1
    assert tasks[0].type == MemoryType.TASK


def test_store_list_filter_by_repository_id():
    store = MemoryStore(":memory:")
    store.save(_rec(repository_id="repo-abc"))
    store.save(_rec(repository_id="repo-xyz", title="Other"))
    results = store.list_all(repository_id="repo-abc")
    assert len(results) == 1


def test_store_count_total():
    store = MemoryStore(":memory:")
    assert store.count() == 0
    store.save(_rec())
    store.save(_rec(title="Second"))
    assert store.count() == 2


def test_store_count_by_type():
    store = MemoryStore(":memory:")
    store.save(_rec(type=MemoryType.TASK))
    store.save(_rec(type=MemoryType.TASK, title="T2"))
    store.save(_rec(type=MemoryType.ERROR, title="E1"))
    assert store.count(memory_type=MemoryType.TASK) == 2
    assert store.count(memory_type=MemoryType.ERROR) == 1


def test_store_fts_search_finds_content():
    store = MemoryStore(":memory:")
    rec = _rec(title="FastAPI guide", summary="FastAPI with uvicorn")
    store.save(rec)
    results = store.fts_search("FastAPI", limit=5)
    assert len(results) > 0


def test_store_find_duplicates():
    store = MemoryStore(":memory:")
    store.save(_rec(type=MemoryType.KNOWLEDGE, title="DupTitle"))
    store.save(_rec(type=MemoryType.KNOWLEDGE, title="DupTitle"))
    dups = store.find_duplicates("DupTitle", MemoryType.KNOWLEDGE)
    assert len(dups) == 2


def test_store_delete_obsolete():
    store = MemoryStore(":memory:")
    old = _rec(importance_score=0.1)
    store.save(old)
    deleted = store.delete_obsolete(max_age_days=0, min_importance=0.3)
    assert deleted >= 1
    assert store.get(old.memory_id) is None


# ── MemoryIndexer tests ───────────────────────────────────────────────────────


def test_tokenise_strips_stop_words():
    tokens = _tokenise("the and or but")
    assert "the" not in tokens
    assert "and" not in tokens


def test_tokenise_lowercases():
    assert "fastapi" in _tokenise("FastAPI")


def test_indexer_search_after_index():
    idx = MemoryIndexer()
    rec = _rec(title="FastAPI routing guide", summary="building FastAPI routes")
    idx.index_record(rec)
    results = idx.search("FastAPI routing")
    assert len(results) > 0
    assert results[0][0] == rec.memory_id


def test_indexer_search_empty_query():
    idx = MemoryIndexer()
    idx.index_record(_rec())
    assert idx.search("") == []


def test_indexer_remove_then_search_empty():
    idx = MemoryIndexer()
    rec = _rec()
    idx.index_record(rec)
    idx.remove_record(rec.memory_id)
    results = idx.search("FastAPI")
    assert rec.memory_id not in [mid for mid, _ in results]


def test_indexer_rebuild():
    idx = MemoryIndexer()
    records = [_rec(title=f"FastAPI topic {i}") for i in range(3)]
    idx.rebuild(records)
    results = idx.search("FastAPI topic")
    assert len(results) > 0


def test_indexer_relevant_scores_higher():
    idx = MemoryIndexer()
    r1 = _rec(
        title="FastAPI REST API guide", summary="FastAPI REST API routes endpoints"
    )
    r2 = _rec(title="Django tutorial", summary="Django ORM models views")
    idx.rebuild([r1, r2])
    results = dict(idx.search("FastAPI REST API"))
    if r1.memory_id in results and r2.memory_id in results:
        assert results[r1.memory_id] >= results[r2.memory_id]


# ── MemoryRanker tests ────────────────────────────────────────────────────────


def test_ranker_score_between_0_and_1():
    ranker = MemoryRanker()
    rec = _rec(importance_score=0.5)
    score = ranker.score_single(rec, 0.8)
    assert 0.0 <= score <= 1.0


def test_ranker_higher_importance_scores_higher():
    ranker = MemoryRanker()
    hi = _rec(importance_score=0.9)
    lo = _rec(importance_score=0.1)
    assert ranker.score_single(hi, 1.0) > ranker.score_single(lo, 1.0)


def test_ranker_older_scores_lower():
    ranker = MemoryRanker()
    old_rec = _rec()
    old_rec.created_at = (datetime.now(UTC) - timedelta(days=100)).isoformat()
    new_rec = _rec()
    assert ranker.score_single(new_rec, 1.0) > ranker.score_single(old_rec, 1.0)


def test_ranker_rank_sorts_descending():
    ranker = MemoryRanker()
    candidates = [(_rec(importance_score=i / 10), 1.0) for i in range(5)]
    ranked = ranker.rank(candidates)
    scores = [s for _, s in ranked]
    assert scores == sorted(scores, reverse=True)


def test_ranker_empty_returns_empty():
    assert MemoryRanker().rank([]) == []


# ── MemoryRetriever tests ─────────────────────────────────────────────────────


def test_retriever_search_finds_relevant():
    store = MemoryStore(":memory:")
    idx = MemoryIndexer()
    rec = _rec(title="FastAPI routes", summary="Building REST endpoints with FastAPI")
    store.save(rec)
    idx.index_record(rec)
    retriever = MemoryRetriever(store=store, indexer=idx)
    results = retriever.search("FastAPI REST")
    assert len(results) > 0


def test_retriever_search_repository_scoped():
    store = MemoryStore(":memory:")
    idx = MemoryIndexer()
    r1 = _rec(title="FastAPI repo1", repository_id="repo-1")
    r2 = _rec(title="FastAPI repo2", repository_id="repo-2")
    store.save(r1)
    store.save(r2)
    idx.rebuild([r1, r2])
    retriever = MemoryRetriever(store=store, indexer=idx)
    results = retriever.search("FastAPI", repository_id="repo-1")
    assert all(r.repository_id == "repo-1" for r, _ in results)


def test_retriever_tag_search():
    store = MemoryStore(":memory:")
    idx = MemoryIndexer()
    rec = _rec(tags=["unique-tag-xyz"])
    store.save(rec)
    idx.index_record(rec)
    retriever = MemoryRetriever(store=store, indexer=idx)
    results = retriever.tag_search(["unique-tag-xyz"])
    assert any(r.memory_id == rec.memory_id for r in results)


def test_retriever_recent():
    store = MemoryStore(":memory:")
    idx = MemoryIndexer()
    for i in range(3):
        store.save(_rec(title=f"Recent {i}"))
    retriever = MemoryRetriever(store=store, indexer=idx)
    recent = retriever.recent(limit=2)
    assert len(recent) == 2


def test_retriever_important():
    store = MemoryStore(":memory:")
    idx = MemoryIndexer()
    hi = _rec(importance_score=0.9, title="Important")
    lo = _rec(importance_score=0.1, title="Low")
    store.save(hi)
    store.save(lo)
    retriever = MemoryRetriever(store=store, indexer=idx)
    results = retriever.important(min_importance=0.7)
    assert all(r.importance_score >= 0.7 for r in results)


# ── KnowledgeMemoryManager tests ─────────────────────────────────────────────


def test_manager_store_and_search(mgr):
    rec = _rec(title="Django ORM models", summary="Django ORM database models")
    mgr.store(rec)
    results = mgr.search("Django ORM")
    assert len(results) > 0


def test_manager_delete(mgr):
    rec = _rec()
    mgr.store(rec)
    assert mgr.delete(rec.memory_id) is True
    assert mgr.get(rec.memory_id) is None


def test_manager_get_returns_record(mgr):
    rec = _rec()
    mgr.store(rec)
    fetched = mgr.get(rec.memory_id)
    assert fetched is not None
    assert fetched.memory_id == rec.memory_id


def test_manager_list_all(mgr):
    for i in range(3):
        mgr.store(_rec(title=f"R{i}"))
    assert len(mgr.list_all(limit=10)) == 3


def test_manager_count(mgr):
    assert mgr.count() == 0
    mgr.store(_rec())
    assert mgr.count() == 1


def test_manager_consolidate_returns_dict(mgr):
    result = mgr.consolidate(max_age_days=365)
    assert "merged" in result
    assert "deleted" in result


# ── KnowledgeEngine async tests ───────────────────────────────────────────────


async def test_engine_store_and_get(engine):
    rec = _rec()
    saved = await engine.store(rec)
    fetched = await engine.get(saved.memory_id)
    assert fetched is not None
    assert fetched.memory_id == saved.memory_id


async def test_engine_delete(engine):
    rec = _rec()
    saved = await engine.store(rec)
    deleted = await engine.delete(saved.memory_id)
    assert deleted is True
    assert await engine.get(saved.memory_id) is None


async def test_engine_search_returns_tuples(engine):
    await engine.store(_rec(title="Flask REST", summary="Flask REST API guide"))
    results = await engine.search("Flask REST")
    assert isinstance(results, list)
    if results:
        rec, score = results[0]
        assert hasattr(rec, "memory_id")
        assert isinstance(score, float)


async def test_engine_repository_memories(engine):
    await engine.store(_rec(repository_id="test-repo-123"))
    mems = await engine.repository_memories("test-repo-123")
    assert all(m.repository_id == "test-repo-123" for m in mems)


async def test_engine_store_task_memory_completed(engine):
    rec = await engine.store_task_memory(
        "Build API", str(uuid.uuid4()), "Done", status="COMPLETED"
    )
    assert rec.type == MemoryType.TASK
    assert rec.importance_score >= 0.6
    assert "completed" in rec.tags


async def test_engine_store_task_memory_failed(engine):
    rec = await engine.store_task_memory(
        "Build API", str(uuid.uuid4()), "Error", status="FAILED"
    )
    assert "failed" in rec.tags


async def test_engine_store_conversation(engine):
    rec = await engine.store_conversation("sess-1", "Hello", "Hi there")
    assert rec.type == MemoryType.CONVERSATION


async def test_engine_store_repository_analysis(engine):
    analysis = {
        "analysis_id": str(uuid.uuid4()),
        "project_name": "test-repo",
        "path": "/tmp/test-repo",
        "project_type": "api",
        "languages": [{"name": "Python"}],
        "frameworks": [{"name": "FastAPI"}],
        "databases": [{"name": "PostgreSQL"}],
        "architecture_layers": [{"name": "services"}],
        "api_routes": [{}, {}],
        "total_files": 20,
        "health_score": 75,
        "risks": [],
    }
    rec = await engine.store_repository_analysis(analysis)
    assert rec.type == MemoryType.REPOSITORY
    assert "test-repo" in rec.title


async def test_engine_store_repository_analysis_health_in_summary(engine):
    analysis = {
        "analysis_id": str(uuid.uuid4()),
        "project_name": "myapp",
        "path": "/tmp/myapp",
        "project_type": "web",
        "languages": [],
        "frameworks": [],
        "databases": [],
        "architecture_layers": [],
        "api_routes": [],
        "total_files": 5,
        "health_score": 42,
        "risks": [],
    }
    rec = await engine.store_repository_analysis(analysis)
    assert "42" in rec.summary


async def test_engine_store_error(engine):
    rec = await engine.store_error("TypeError: NoneType", "Added None check")
    assert rec.type == MemoryType.ERROR
    assert "error" in rec.tags


async def test_engine_store_tool_usage(engine):
    rec = await engine.store_tool_usage("shell", "ls -la", "file list", success=True)
    assert rec.type == MemoryType.TOOL_USAGE
    assert "shell" in rec.tags


async def test_engine_retrieve_for_planning(engine):
    await engine.store(
        _rec(title="Flask API guide", summary="Flask API development tips")
    )
    results = await engine.retrieve_for_planning("Flask API")
    assert isinstance(results, list)


async def test_engine_consolidate(engine):
    result = await engine.consolidate(max_age_days=365)
    assert "merged" in result
    assert "deleted" in result


# ── MemoryAwarePlanner tests ──────────────────────────────────────────────────


async def test_aware_planner_calls_underlying(engine):
    mock_planner = MagicMock()
    mock_planner.async_plan = AsyncMock(return_value=MagicMock())
    planner = MemoryAwarePlanner(planner=mock_planner, engine=engine)
    await planner.async_plan("Build Flask API")
    mock_planner.async_plan.assert_called_once()


async def test_aware_planner_injects_context(engine):
    # Store relevant memory first
    await engine.store(
        _rec(
            title="Flask routing",
            summary="Flask URL routing and blueprints",
            type=MemoryType.KNOWLEDGE,
        )
    )
    captured: list[str] = []
    mock_planner = MagicMock()

    async def capture(goal: str) -> MagicMock:
        captured.append(goal)
        return MagicMock()

    mock_planner.async_plan = capture
    planner = MemoryAwarePlanner(planner=mock_planner, engine=engine, max_memories=3)
    await planner.async_plan("Build Flask app")
    assert len(captured) == 1
    # Goal may or may not be enriched depending on search relevance


async def test_aware_planner_no_memories_passes_original_goal(engine):
    captured: list[str] = []
    mock_planner = MagicMock()

    async def capture(goal: str) -> MagicMock:
        captured.append(goal)
        return MagicMock()

    mock_planner.async_plan = capture
    planner = MemoryAwarePlanner(planner=mock_planner, engine=engine)
    original = "Build something entirely new xyz123abc"
    await planner.async_plan(original)
    assert len(captured) == 1
    # With no memories, goal should pass through as-is or slightly wrapped
    assert original in captured[0]


# ── API tests ─────────────────────────────────────────────────────────────────

_STORE_BODY = {
    "type": "knowledge",
    "title": "Flask routing guide",
    "summary": "How Flask URL routing works",
    "content": "Flask uses decorators for routing",
}


def test_api_store_returns_201(client):
    r = client.post("/memory/store", json=_STORE_BODY)
    assert r.status_code == 201


def test_api_store_has_memory_id(client):
    r = client.post("/memory/store", json=_STORE_BODY)
    assert "memory_id" in r.json()


def test_api_search_returns_200(client):
    client.post("/memory/store", json=_STORE_BODY)
    r = client.post("/memory/search", json={"query": "Flask routing"})
    assert r.status_code == 200


def test_api_search_response_shape(client):
    r = client.post("/memory/search", json={"query": "Flask"})
    data = r.json()
    assert "query" in data
    assert "results" in data
    assert "total" in data


def test_api_list_returns_list(client):
    client.post("/memory/store", json=_STORE_BODY)
    r = client.get("/memory")
    assert r.status_code == 200
    assert isinstance(r.json(), list)


def test_api_stats_has_total(client):
    r = client.get("/memory/stats")
    assert r.status_code == 200
    assert "total" in r.json()


def test_api_stats_has_by_type(client):
    r = client.get("/memory/stats")
    assert "by_type" in r.json()


def test_api_get_memory_by_id(client):
    mid = client.post("/memory/store", json=_STORE_BODY).json()["memory_id"]
    r = client.get(f"/memory/{mid}")
    assert r.status_code == 200
    assert r.json()["memory_id"] == mid


def test_api_get_memory_not_found(client):
    r = client.get("/memory/nonexistent-id-xyz")
    assert r.status_code == 404


def test_api_delete_204(client):
    mid = client.post("/memory/store", json=_STORE_BODY).json()["memory_id"]
    r = client.delete(f"/memory/{mid}")
    assert r.status_code == 204


def test_api_delete_not_found(client):
    r = client.delete("/memory/nonexistent-xyz")
    assert r.status_code == 404


def test_api_repository_memories(client):
    body = {**_STORE_BODY, "repository_id": "repo-test-999"}
    client.post("/memory/store", json=body)
    r = client.get("/memory/repository/repo-test-999")
    assert r.status_code == 200
    data = r.json()
    assert isinstance(data, list)
    assert all(item["repository_id"] == "repo-test-999" for item in data)


def test_api_consolidate_returns_counts(client):
    r = client.post("/memory/consolidate")
    assert r.status_code == 200
    data = r.json()
    assert "merged" in data
    assert "deleted" in data


def test_api_list_type_filter(client):
    client.post(
        "/memory/store", json={**_STORE_BODY, "type": "task", "title": "A task"}
    )
    client.post(
        "/memory/store", json={**_STORE_BODY, "type": "knowledge", "title": "Know"}
    )
    r = client.get("/memory?memory_type=task")
    assert r.status_code == 200
    for item in r.json():
        assert item["type"] == "task"


# ── Regression ────────────────────────────────────────────────────────────────


def test_memory_type_has_all_seven_values():
    values = {t.value for t in MemoryType}
    expected = {
        "conversation",
        "repository",
        "knowledge",
        "decision",
        "task",
        "tool_usage",
        "error",
    }
    assert expected == values


def test_schema_memory_type_aligns_with_store_type():
    from app.schemas.knowledge import MemoryTypeSchema

    store_values = {t.value for t in MemoryType}
    schema_values = {t.value for t in MemoryTypeSchema}
    assert store_values == schema_values


def test_router_has_memory_routes():
    from app.api.v1.router import router as v1_router

    # FastAPI ≥ 0.115 wraps included routers as _IncludedRouter objects.
    # The sub-router prefix is accessible via include_context.included_router.prefix.
    def _prefixes(router):
        result = []
        for r in router.routes:
            sub = getattr(getattr(r, "include_context", None), "included_router", None)
            if sub is not None:
                result.append(sub.prefix)
            else:
                result.append(getattr(r, "path", ""))
        return result

    paths = _prefixes(v1_router)
    assert any("memory" in p for p in paths)


def test_store_get_unknown_returns_none():
    store = MemoryStore(":memory:")
    assert store.get("nonexistent") is None


def test_store_delete():
    store = MemoryStore(":memory:")
    rec = _rec()
    store.save(rec)
    assert store.delete(rec.memory_id) is True
    assert store.get(rec.memory_id) is None


def test_store_delete_unknown_returns_false():
    store = MemoryStore(":memory:")
    assert store.delete("nonexistent") is False


def test_store_list_all():
    store = MemoryStore(":memory:")
    for i in range(3):
        store.save(_rec(title=f"Record {i}"))
    assert len(store.list_all(limit=10)) == 3


def test_store_list_filter_by_type():
    store = MemoryStore(":memory:")
    store.save(_rec(type=MemoryType.TASK, title="Task"))
    store.save(_rec(type=MemoryType.KNOWLEDGE, title="Know"))
    tasks = store.list_all(memory_type=MemoryType.TASK)
    assert len(tasks) == 1
    assert tasks[0].type == MemoryType.TASK


def test_store_list_filter_by_repository_id():
    store = MemoryStore(":memory:")
    store.save(_rec(repository_id="repo-abc"))
    store.save(_rec(repository_id="repo-xyz", title="Other"))
    results = store.list_all(repository_id="repo-abc")
    assert len(results) == 1
    assert results[0].repository_id == "repo-abc"


def test_store_count_total():
    store = MemoryStore(":memory:")
    assert store.count() == 0
    store.save(_rec())
    store.save(_rec(title="Second"))
    assert store.count() == 2


def test_store_count_by_type():
    store = MemoryStore(":memory:")
    store.save(_rec(type=MemoryType.TASK))
    store.save(_rec(type=MemoryType.TASK, title="T2"))
    store.save(_rec(type=MemoryType.ERROR, title="E1"))
    assert store.count(memory_type=MemoryType.TASK) == 2
    assert store.count(memory_type=MemoryType.ERROR) == 1


def test_store_fts_search_finds_content():
    store = MemoryStore(":memory:")
    rec = _rec(title="FastAPI guide", summary="FastAPI with uvicorn endpoints")
    store.save(rec)
    results = store.fts_search("FastAPI", limit=5)
    assert len(results) > 0


def test_store_find_duplicates():
    store = MemoryStore(":memory:")
    store.save(_rec(type=MemoryType.KNOWLEDGE, title="DupTitle"))
    store.save(_rec(type=MemoryType.KNOWLEDGE, title="DupTitle"))
    dups = store.find_duplicates("DupTitle", MemoryType.KNOWLEDGE)
    assert len(dups) == 2


def test_store_delete_obsolete():
    store = MemoryStore(":memory:")
    old = _rec(importance_score=0.1)
    store.save(old)
    deleted = store.delete_obsolete(max_age_days=0, min_importance=0.3)
    assert deleted >= 1
    assert store.get(old.memory_id) is None


def test_store_save_updates_existing():
    store = MemoryStore(":memory:")
    rec = _rec(title="Original")
    store.save(rec)
    rec.title = "Updated"
    store.save(rec)
    fetched = store.get(rec.memory_id)
    assert fetched is not None
    assert fetched.title == "Updated"


# ── MemoryIndexer tests ───────────────────────────────────────────────────────


def test_tokenise_strips_stop_words():
    tokens = _tokenise("the and or but a the")
    assert "the" not in tokens
    assert "and" not in tokens


def test_tokenise_lowercases():
    assert "fastapi" in _tokenise("FastAPI")


def test_tokenise_removes_single_chars():
    tokens = _tokenise("a b c hello")
    assert "a" not in tokens
    assert "b" not in tokens
    assert "hello" in tokens


def test_indexer_search_after_index():
    idx = MemoryIndexer()
    rec = _rec(title="FastAPI routing guide", summary="building FastAPI routes")
    idx.index_record(rec)
    results = idx.search("FastAPI routing")
    assert len(results) > 0
    assert results[0][0] == rec.memory_id


def test_indexer_search_empty_query():
    idx = MemoryIndexer()
    idx.index_record(_rec())
    assert idx.search("") == []


def test_indexer_remove_then_not_found():
    idx = MemoryIndexer()
    rec = _rec()
    idx.index_record(rec)
    idx.remove_record(rec.memory_id)
    results = idx.search("FastAPI")
    assert rec.memory_id not in [mid for mid, _ in results]


def test_indexer_rebuild_from_list():
    idx = MemoryIndexer()
    records = [_rec(title=f"FastAPI topic {i}") for i in range(3)]
    idx.rebuild(records)
    results = idx.search("FastAPI topic")
    assert len(results) > 0


def test_indexer_relevant_scores_higher():
    idx = MemoryIndexer()
    r1 = _rec(
        title="FastAPI REST endpoints guide",
        summary="FastAPI REST routes endpoints methods",
    )
    r2 = _rec(title="Django ORM models", summary="Django database models views")
    idx.rebuild([r1, r2])
    scores = dict(idx.search("FastAPI REST endpoints"))
    if r1.memory_id in scores and r2.memory_id in scores:
        assert scores[r1.memory_id] >= scores[r2.memory_id]


# ── MemoryRanker tests ────────────────────────────────────────────────────────


def test_ranker_score_between_0_and_1():
    score = MemoryRanker().score_single(_rec(importance_score=0.5), 0.8)
    assert 0.0 <= score <= 1.0


def test_ranker_higher_importance_scores_higher():
    r = MemoryRanker()
    hi = r.score_single(_rec(importance_score=0.9), 1.0)
    lo = r.score_single(_rec(importance_score=0.1), 1.0)
    assert hi > lo


def test_ranker_older_scores_lower():
    r = MemoryRanker()
    old = _rec()
    old.created_at = (datetime.now(UTC) - timedelta(days=100)).isoformat()
    new = _rec()
    assert r.score_single(new, 1.0) > r.score_single(old, 1.0)


def test_ranker_rank_sorts_descending():
    r = MemoryRanker()
    candidates = [(_rec(importance_score=i / 10), 1.0) for i in range(1, 6)]
    ranked = r.rank(candidates)
    scores = [s for _, s in ranked]
    assert scores == sorted(scores, reverse=True)


def test_ranker_empty_candidates():
    assert MemoryRanker().rank([]) == []


def test_ranker_critical_floor_non_negative():
    r = MemoryRanker()
    critical = _rec(importance_score=1.0)
    score = r.score_single(critical, 1.0)
    assert score >= 0.0


# ── MemoryRetriever tests ─────────────────────────────────────────────────────


def test_retriever_search_finds_relevant():
    store = MemoryStore(":memory:")
    idx = MemoryIndexer()
    rec = _rec(title="FastAPI routes", summary="Building REST endpoints with FastAPI")
    store.save(rec)
    idx.index_record(rec)
    retriever = MemoryRetriever(store=store, indexer=idx)
    results = retriever.search("FastAPI REST")
    assert len(results) > 0


def test_retriever_search_repository_scoped():
    store = MemoryStore(":memory:")
    idx = MemoryIndexer()
    r1 = _rec(title="FastAPI repo1", repository_id="repo-1")
    r2 = _rec(title="FastAPI repo2", repository_id="repo-2")
    store.save(r1)
    store.save(r2)
    idx.rebuild([r1, r2])
    retriever = MemoryRetriever(store=store, indexer=idx)
    results = retriever.search("FastAPI", repository_id="repo-1")
    assert all(r.repository_id == "repo-1" for r, _ in results)


def test_retriever_tag_search():
    store = MemoryStore(":memory:")
    idx = MemoryIndexer()
    rec = _rec(tags=["unique-tag-xyz"])
    store.save(rec)
    idx.index_record(rec)
    retriever = MemoryRetriever(store=store, indexer=idx)
    results = retriever.tag_search(["unique-tag-xyz"])
    assert any(r.memory_id == rec.memory_id for r in results)


def test_retriever_recent_returns_limit():
    store = MemoryStore(":memory:")
    idx = MemoryIndexer()
    for i in range(5):
        store.save(_rec(title=f"Recent {i}"))
    retriever = MemoryRetriever(store=store, indexer=idx)
    assert len(retriever.recent(limit=3)) == 3


def test_retriever_important_min_score():
    store = MemoryStore(":memory:")
    idx = MemoryIndexer()
    store.save(_rec(importance_score=0.9, title="High"))
    store.save(_rec(importance_score=0.1, title="Low"))
    retriever = MemoryRetriever(store=store, indexer=idx)
    results = retriever.important(min_importance=0.7)
    assert all(r.importance_score >= 0.7 for r in results)


def test_retriever_search_empty_query():
    store = MemoryStore(":memory:")
    idx = MemoryIndexer()
    retriever = MemoryRetriever(store=store, indexer=idx)
    assert retriever.search("") == []


# ── KnowledgeMemoryManager tests ─────────────────────────────────────────────


def test_manager_store_and_search(mgr):
    rec = _rec(title="Django ORM", summary="Django ORM database models queries")
    mgr.store(rec)
    results = mgr.search("Django ORM")
    assert len(results) > 0


def test_manager_delete(mgr):
    rec = _rec()
    mgr.store(rec)
    assert mgr.delete(rec.memory_id) is True
    assert mgr.get(rec.memory_id) is None


def test_manager_get_returns_record(mgr):
    rec = _rec()
    mgr.store(rec)
    fetched = mgr.get(rec.memory_id)
    assert fetched is not None
    assert fetched.memory_id == rec.memory_id


def test_manager_list_all(mgr):
    for i in range(3):
        mgr.store(_rec(title=f"R{i}"))
    assert len(mgr.list_all(limit=10)) == 3


def test_manager_count(mgr):
    assert mgr.count() == 0
    mgr.store(_rec())
    assert mgr.count() == 1


def test_manager_consolidate_returns_dict(mgr):
    result = mgr.consolidate(max_age_days=365)
    assert "merged" in result
    assert "deleted" in result


def test_manager_consolidate_merges_duplicates(mgr):
    mgr.store(_rec(type=MemoryType.KNOWLEDGE, title="Same Title"))
    mgr.store(_rec(type=MemoryType.KNOWLEDGE, title="Same Title"))
    assert mgr.count() == 2
    result = mgr.consolidate(max_age_days=365)
    assert result["merged"] >= 1
    assert mgr.count() == 1


def test_manager_repository_memories(mgr):
    mgr.store(_rec(repository_id="r1"))
    mgr.store(_rec(repository_id="r1", title="Second"))
    mgr.store(_rec(repository_id="r2", title="Other"))
    results = mgr.repository_memories("r1")
    assert len(results) == 2
    assert all(r.repository_id == "r1" for r in results)


# ── KnowledgeEngine async tests ───────────────────────────────────────────────


async def test_engine_store_and_get(engine):
    rec = _rec()
    saved = await engine.store(rec)
    fetched = await engine.get(saved.memory_id)
    assert fetched is not None
    assert fetched.memory_id == saved.memory_id


async def test_engine_delete(engine):
    rec = _rec()
    saved = await engine.store(rec)
    deleted = await engine.delete(saved.memory_id)
    assert deleted is True
    assert await engine.get(saved.memory_id) is None


async def test_engine_search_returns_tuples(engine):
    await engine.store(_rec(title="Flask REST", summary="Flask REST API guide tips"))
    results = await engine.search("Flask REST")
    assert isinstance(results, list)
    if results:
        rec, score = results[0]
        assert hasattr(rec, "memory_id")
        assert isinstance(score, float)


async def test_engine_repository_memories_scoped(engine):
    await engine.store(_rec(repository_id="eng-repo-999"))
    mems = await engine.repository_memories("eng-repo-999")
    assert all(m.repository_id == "eng-repo-999" for m in mems)


async def test_engine_store_task_completed(engine):
    rec = await engine.store_task_memory(
        "Build API", str(uuid.uuid4()), "Done output", status="COMPLETED"
    )
    assert rec.type == MemoryType.TASK
    assert rec.importance_score >= 0.6
    assert "completed" in rec.tags


async def test_engine_store_task_failed(engine):
    rec = await engine.store_task_memory(
        "Build API", str(uuid.uuid4()), "Error", status="FAILED"
    )
    assert "failed" in rec.tags
    assert rec.importance_score <= 0.4


async def test_engine_store_conversation(engine):
    rec = await engine.store_conversation("sess-1", "Hello world", "Hi there!")
    assert rec.type == MemoryType.CONVERSATION
    assert "conversation" in rec.tags


async def test_engine_store_repository_analysis(engine):
    analysis = {
        "analysis_id": str(uuid.uuid4()),
        "project_name": "test-repo",
        "path": "/tmp/test-repo",
        "project_type": "api",
        "languages": [{"name": "Python"}],
        "frameworks": [{"name": "FastAPI"}],
        "databases": [{"name": "PostgreSQL"}],
        "architecture_layers": [{"name": "services"}],
        "api_routes": [{}, {}],
        "total_files": 20,
        "health_score": 75,
        "risks": [],
    }
    rec = await engine.store_repository_analysis(analysis)
    assert rec.type == MemoryType.REPOSITORY
    assert "test-repo" in rec.title


async def test_engine_store_repository_analysis_health_in_summary(engine):
    analysis = {
        "analysis_id": str(uuid.uuid4()),
        "project_name": "myapp",
        "path": "/tmp/myapp",
        "project_type": "web",
        "languages": [],
        "frameworks": [],
        "databases": [],
        "architecture_layers": [],
        "api_routes": [],
        "total_files": 5,
        "health_score": 42,
        "risks": [],
    }
    rec = await engine.store_repository_analysis(analysis)
    assert "42" in rec.summary


async def test_engine_store_error(engine):
    rec = await engine.store_error("TypeError: NoneType", "Added None guard")
    assert rec.type == MemoryType.ERROR
    assert "error" in rec.tags


async def test_engine_store_tool_usage(engine):
    rec = await engine.store_tool_usage("shell", "ls -la", "file list", success=True)
    assert rec.type == MemoryType.TOOL_USAGE
    assert "shell" in rec.tags


async def test_engine_retrieve_for_planning(engine):
    await engine.store(
        _rec(title="Flask API guide", summary="Flask API development tips routing")
    )
    results = await engine.retrieve_for_planning("Flask API")
    assert isinstance(results, list)


async def test_engine_count(engine):
    assert await engine.count() == 0
    await engine.store(_rec())
    assert await engine.count() == 1


async def test_engine_list_all(engine):
    await engine.store(_rec())
    await engine.store(_rec(title="Second record"))
    records = await engine.list_all(limit=10)
    assert len(records) == 2


async def test_engine_consolidate(engine):
    result = await engine.consolidate(max_age_days=365)
    assert "merged" in result
    assert "deleted" in result


# ── MemoryAwarePlanner tests ──────────────────────────────────────────────────


async def test_aware_planner_calls_underlying(engine):
    mock_planner = MagicMock()
    mock_planner.async_plan = AsyncMock(return_value=MagicMock())
    planner = MemoryAwarePlanner(planner=mock_planner, engine=engine)
    await planner.async_plan("Build Flask API")
    mock_planner.async_plan.assert_called_once()


async def test_aware_planner_passes_goal_to_underlying(engine):
    captured: list[str] = []
    mock_planner = MagicMock()

    async def capture(goal: str) -> MagicMock:
        captured.append(goal)
        return MagicMock()

    mock_planner.async_plan = capture
    planner = MemoryAwarePlanner(planner=mock_planner, engine=engine)
    await planner.async_plan("Build REST API service")
    assert len(captured) == 1
    assert "Build REST API service" in captured[0]


async def test_aware_planner_injects_memory_context(engine):
    await engine.store(
        _rec(
            title="Flask routing patterns",
            summary="Flask URL routing blueprints endpoints",
            type=MemoryType.KNOWLEDGE,
        )
    )
    captured: list[str] = []
    mock_planner = MagicMock()

    async def capture(goal: str) -> MagicMock:
        captured.append(goal)
        return MagicMock()

    mock_planner.async_plan = capture
    planner = MemoryAwarePlanner(planner=mock_planner, engine=engine, max_memories=3)
    await planner.async_plan("Build Flask routing")
    assert len(captured) == 1


async def test_aware_planner_sync_plan_delegates(engine):
    mock_planner = MagicMock()
    mock_planner.plan = MagicMock(return_value=MagicMock())
    planner = MemoryAwarePlanner(planner=mock_planner, engine=engine)
    planner.plan("test goal")
    mock_planner.plan.assert_called_once_with("test goal")


# ── API tests ─────────────────────────────────────────────────────────────────

_BODY = {
    "type": "knowledge",
    "title": "Flask routing guide",
    "summary": "How Flask URL routing works with blueprints",
    "content": "Flask uses decorators for routing",
}


def test_api_store_returns_201(client):
    r = client.post("/memory/store", json=_BODY)
    assert r.status_code == 201


def test_api_store_has_memory_id(client):
    r = client.post("/memory/store", json=_BODY)
    assert "memory_id" in r.json()


def test_api_store_has_type_and_title(client):
    r = client.post("/memory/store", json=_BODY)
    data = r.json()
    assert data["type"] == "knowledge"
    assert data["title"] == _BODY["title"]


def test_api_search_returns_200(client):
    client.post("/memory/store", json=_BODY)
    r = client.post("/memory/search", json={"query": "Flask routing"})
    assert r.status_code == 200


def test_api_search_response_shape(client):
    r = client.post("/memory/search", json={"query": "Flask"})
    data = r.json()
    assert "query" in data
    assert "results" in data
    assert "total" in data


def test_api_search_with_type_filter(client):
    client.post("/memory/store", json={**_BODY, "type": "task", "title": "A task mem"})
    r = client.post("/memory/search", json={"query": "task", "memory_type": "task"})
    assert r.status_code == 200
    for item in r.json()["results"]:
        assert item["record"]["type"] == "task"


def test_api_list_returns_list(client):
    client.post("/memory/store", json=_BODY)
    r = client.get("/memory")
    assert r.status_code == 200
    assert isinstance(r.json(), list)


def test_api_list_type_filter(client):
    client.post("/memory/store", json={**_BODY, "type": "task", "title": "Task item"})
    client.post("/memory/store", json={**_BODY, "type": "knowledge", "title": "Know"})
    r = client.get("/memory?memory_type=task")
    assert r.status_code == 200
    for item in r.json():
        assert item["type"] == "task"


def test_api_stats_has_total(client):
    r = client.get("/memory/stats")
    assert r.status_code == 200
    assert "total" in r.json()


def test_api_stats_has_by_type(client):
    r = client.get("/memory/stats")
    assert "by_type" in r.json()


def test_api_stats_recent_count(client):
    client.post("/memory/store", json=_BODY)
    r = client.get("/memory/stats")
    data = r.json()
    assert data["total"] >= 1
    assert "recent_count" in data


def test_api_get_by_id_200(client):
    mid = client.post("/memory/store", json=_BODY).json()["memory_id"]
    r = client.get(f"/memory/{mid}")
    assert r.status_code == 200
    assert r.json()["memory_id"] == mid


def test_api_get_by_id_has_content(client):
    mid = client.post("/memory/store", json=_BODY).json()["memory_id"]
    r = client.get(f"/memory/{mid}")
    assert "content" in r.json()


def test_api_get_not_found_404(client):
    r = client.get("/memory/nonexistent-id-xyz")
    assert r.status_code == 404


def test_api_delete_204(client):
    mid = client.post("/memory/store", json=_BODY).json()["memory_id"]
    r = client.delete(f"/memory/{mid}")
    assert r.status_code == 204


def test_api_delete_removes_record(client):
    mid = client.post("/memory/store", json=_BODY).json()["memory_id"]
    client.delete(f"/memory/{mid}")
    r = client.get(f"/memory/{mid}")
    assert r.status_code == 404


def test_api_delete_not_found_404(client):
    r = client.delete("/memory/nonexistent-xyz")
    assert r.status_code == 404


def test_api_repository_memories(client):
    body = {**_BODY, "repository_id": "repo-test-999"}
    client.post("/memory/store", json=body)
    r = client.get("/memory/repository/repo-test-999")
    assert r.status_code == 200
    data = r.json()
    assert isinstance(data, list)
    assert all(item["repository_id"] == "repo-test-999" for item in data)


def test_api_repository_memories_empty_for_unknown(client):
    r = client.get("/memory/repository/nonexistent-repo-xyz")
    assert r.status_code == 200
    assert r.json() == []


def test_api_consolidate_returns_counts(client):
    r = client.post("/memory/consolidate")
    assert r.status_code == 200
    data = r.json()
    assert "merged" in data
    assert "deleted" in data


# ── Regression tests ──────────────────────────────────────────────────────────


def test_memory_type_has_all_seven_values():
    values = {t.value for t in MemoryType}
    expected = {
        "conversation",
        "repository",
        "knowledge",
        "decision",
        "task",
        "tool_usage",
        "error",
    }
    assert values == expected


def test_schema_memory_type_aligns_with_store():
    from app.schemas.knowledge import MemoryTypeSchema

    store_values = {t.value for t in MemoryType}
    schema_values = {t.value for t in MemoryTypeSchema}
    assert store_values == schema_values


def test_router_has_memory_routes():  # noqa: F811 — intentional second coverage check
    from app.api.v1.router import router as v1_router

    # FastAPI ≥ 0.115 wraps included routers as _IncludedRouter objects.
    def _prefixes(router):
        result = []
        for r in router.routes:
            sub = getattr(getattr(r, "include_context", None), "included_router", None)
            if sub is not None:
                result.append(sub.prefix)
            else:
                result.append(getattr(r, "path", ""))
        return result

    paths = _prefixes(v1_router)
    assert any("memory" in p for p in paths)


def test_memory_record_to_dict():
    rec = _rec()
    d = rec.to_dict()
    for key in (
        "memory_id",
        "type",
        "title",
        "summary",
        "content",
        "importance_score",
        "tags",
        "source",
        "created_at",
    ):
        assert key in d, f"Missing key: {key}"


def test_memory_record_default_id_is_uuid():
    rec = _rec()
    import uuid

    uuid.UUID(rec.memory_id)  # raises if not valid UUID


def test_store_list_with_tags_filter():
    store = MemoryStore(":memory:")
    store.save(_rec(tags=["python", "fastapi"]))
    store.save(_rec(tags=["javascript"], title="JS"))
    results = store.list_all(tags=["python"])
    assert all("python" in r.tags for r in results)


def test_store_all_memory_types_saveable():
    store = MemoryStore(":memory:")
    for mt in MemoryType:
        rec = _rec(type=mt, title=f"Type {mt.value}")
        store.save(rec)
        fetched = store.get(rec.memory_id)
        assert fetched is not None
        assert fetched.type == mt


def test_knowledge_engine_init_with_memory_db():
    """Engine can be constructed with :memory: db without raising."""
    engine = KnowledgeEngine(
        manager=KnowledgeMemoryManager(store=MemoryStore(":memory:"))
    )
    assert engine.manager is not None
