"""Tests for Sprint 5 — AI Runtime & Conversation Engine.

Coverage
--------
PromptRenderer
  - render_chat_system / render_base_system / render_user_turn / render_tool_result
  - validate() rejects blank and oversized text
  - estimate_tokens() heuristic
  - PromptValidationError on missing required vars

ConversationContext
  - add_user/assistant messages
  - max_history eviction
  - to_runtime_messages includes system prompt
  - estimate_tokens heuristic
  - clear_history

ConversationRequest / ConversationResponse
  - dataclass defaults
  - error_response factory

ConversationService
  - chat() succeeds and returns ConversationResponse
  - chat() retries on transient errors
  - chat() returns TIMEOUT status on timeout
  - chat() returns ERROR after all retries exhausted
  - stream() yields chunks ending with done=True
  - stream() handles runtime errors gracefully
  - list_models() delegates to runtime
  - memory save/load round-trip

Chat API endpoints
  - POST /api/v1/chat → 200
  - POST /api/v1/chat with missing message → 422
  - POST /api/v1/chat when kernel not initialized → 503
  - POST /api/v1/chat/stream → 200 with SSE content-type
  - GET  /api/v1/chat/models → 200
  - GET  /api/v1/chat/models when kernel not initialized → 503
"""

from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.conversation.models import (
    ConversationContext,
    ConversationRequest,
    ConversationResponse,
    ConversationStatus,
    MessageRole,
    StreamChunk,
)
from app.conversation.service import ConversationService
from app.prompts.renderer import PromptRenderer, PromptValidationError
from app.prompts.template_loader import TemplateLoader
from app.runtime.runtime import ChatResponse, Message


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────


def _make_runtime(reply: str = "Hello!", model: str = "llama3:8b") -> MagicMock:
    """Return a mock RuntimeManager whose chat() resolves to a ChatResponse."""
    runtime = MagicMock()
    runtime.default_runtime_name = "ollama"
    runtime.get_runtime = MagicMock(return_value=MagicMock(
        list_models=AsyncMock(return_value=["llama3:8b", "mistral:7b"]),
    ))
    runtime.chat = AsyncMock(
        return_value=ChatResponse(
            model=model,
            message=Message(role="assistant", content=reply),
            done=True,
            prompt_tokens=10,
            response_tokens=5,
            duration_ms=42.0,
        )
    )
    runtime.health = AsyncMock(return_value={"ollama": {"status": "healthy"}})
    return runtime


def _make_service(
    reply: str = "Hello!",
    memory: MagicMock | None = None,
) -> ConversationService:
    """Return a ConversationService with a mocked runtime."""
    return ConversationService(
        runtime_manager=_make_runtime(reply),
        memory_manager=memory,
    )


# ─────────────────────────────────────────────────────────────────────────────
# PromptRenderer tests
# ─────────────────────────────────────────────────────────────────────────────


def test_render_chat_system_returns_non_empty() -> None:
    r = PromptRenderer()
    result = r.render_chat_system()
    assert len(result) > 10
    assert "assistant" in result.lower() or "lish" in result.lower()


def test_render_base_system_includes_name_and_role() -> None:
    r = PromptRenderer()
    result = r.render_base_system(name="Alice", role="researcher")
    assert "Alice" in result
    assert "researcher" in result


def test_render_base_system_includes_tools() -> None:
    r = PromptRenderer()
    result = r.render_base_system(name="Bob", role="writer", tools=["web_search"])
    assert "web_search" in result


def test_render_user_turn() -> None:
    r = PromptRenderer()
    result = r.render_user_turn("Summarise this article.")
    assert "Summarise" in result


def test_render_tool_result() -> None:
    r = PromptRenderer()
    result = r.render_tool_result("web_search", "Found 10 results.")
    assert "web_search" in result
    assert "Found 10 results" in result


def test_validate_raises_on_empty() -> None:
    r = PromptRenderer()
    with pytest.raises(PromptValidationError, match="too short"):
        r.validate("")


def test_validate_raises_on_whitespace_only() -> None:
    r = PromptRenderer()
    with pytest.raises(PromptValidationError, match="too short"):
        r.validate("   ")


def test_validate_raises_on_oversized() -> None:
    r = PromptRenderer()
    big = "x" * 33_000
    with pytest.raises(PromptValidationError, match="maximum"):
        r.validate(big)


def test_validate_passes_normal_text() -> None:
    r = PromptRenderer()
    r.validate("This is a normal prompt.")  # should not raise


def test_render_raises_on_missing_required_var() -> None:
    r = PromptRenderer()
    with pytest.raises(PromptValidationError, match="missing from context"):
        r.render("user_turn", {}, required_vars=["instruction"])


def test_estimate_tokens_heuristic() -> None:
    r = PromptRenderer()
    assert r.estimate_tokens("hello") == 1         # 5 chars → 1 token
    assert r.estimate_tokens("a" * 100) == 25      # 100 chars → 25 tokens
    assert r.estimate_tokens("") == 1              # minimum 1


def test_render_string_direct() -> None:
    r = PromptRenderer()
    result = r.render_string("Hello {{ name }}!", {"name": "World"})
    assert result == "Hello World!"


def test_template_loader_list_builtin() -> None:
    loader = TemplateLoader()
    builtins = loader.list_builtin()
    assert "base_system" in builtins
    assert "chat_system" in builtins
    assert "user_turn" in builtins
    assert "tool_result" in builtins


def test_template_loader_file_resolution() -> None:
    """Built-in template files are loaded from the templates/ directory."""
    loader = TemplateLoader()
    src = loader.load("chat_system")
    assert "assistant" in src.lower() or "lish" in src.lower()


def test_template_loader_not_found_raises() -> None:
    loader = TemplateLoader()
    with pytest.raises(FileNotFoundError, match="not found"):
        loader.load("nonexistent_template_xyz")


# ─────────────────────────────────────────────────────────────────────────────
# ConversationContext tests
# ─────────────────────────────────────────────────────────────────────────────


def test_context_initial_state() -> None:
    ctx = ConversationContext(session_id="s1", system_prompt="Be helpful.")
    assert ctx.session_id == "s1"
    assert ctx.system_prompt == "Be helpful."
    assert ctx.messages == []


def test_context_add_user_and_assistant() -> None:
    ctx = ConversationContext()
    ctx.add_user_message("Hello")
    ctx.add_assistant_message("Hi there!")
    assert len(ctx.messages) == 2
    assert ctx.messages[0].role == MessageRole.USER
    assert ctx.messages[1].role == MessageRole.ASSISTANT


def test_context_to_runtime_messages_includes_system() -> None:
    ctx = ConversationContext(system_prompt="You are helpful.")
    ctx.add_user_message("Hello")
    msgs = ctx.to_runtime_messages()
    assert msgs[0]["role"] == "system"
    assert msgs[0]["content"] == "You are helpful."
    assert msgs[1]["role"] == "user"


def test_context_to_runtime_messages_no_system() -> None:
    ctx = ConversationContext()
    ctx.add_user_message("Hello")
    msgs = ctx.to_runtime_messages()
    assert msgs[0]["role"] == "user"


def test_context_max_history_eviction() -> None:
    ctx = ConversationContext(max_history=3)
    for i in range(5):
        ctx.add_user_message(f"msg {i}")
    assert len(ctx.messages) == 3
    assert ctx.messages[0].content == "msg 2"


def test_context_estimate_tokens() -> None:
    ctx = ConversationContext(system_prompt="a" * 40)
    ctx.add_user_message("b" * 40)
    tokens = ctx.estimate_tokens()
    assert tokens == 20  # (40 + 40) // 4


def test_context_clear_history() -> None:
    ctx = ConversationContext()
    ctx.add_user_message("Hello")
    ctx.add_assistant_message("Hi")
    ctx.clear_history()
    assert ctx.messages == []


def test_context_add_message_explicit_role() -> None:
    ctx = ConversationContext()
    ctx.add_message(MessageRole.ASSISTANT, "I am an AI.")
    assert ctx.messages[0].role == MessageRole.ASSISTANT


# ─────────────────────────────────────────────────────────────────────────────
# ConversationRequest / ConversationResponse tests
# ─────────────────────────────────────────────────────────────────────────────


def test_request_defaults() -> None:
    req = ConversationRequest(message="Hello")
    assert req.temperature == 0.7
    assert req.max_tokens == 2048
    assert req.stream is False
    assert req.session_id != ""


def test_response_error_factory() -> None:
    resp = ConversationResponse.error_response(
        session_id="s1",
        error="Something went wrong",
    )
    assert resp.status == ConversationStatus.ERROR
    assert resp.error == "Something went wrong"
    assert resp.message == ""


def test_stream_chunk_defaults() -> None:
    chunk = StreamChunk(session_id="s1", delta="hello")
    assert not chunk.done
    assert chunk.model == ""


# ─────────────────────────────────────────────────────────────────────────────
# ConversationService tests
# ─────────────────────────────────────────────────────────────────────────────


async def test_service_chat_success() -> None:
    svc = _make_service(reply="The capital is Paris.")
    req = ConversationRequest(message="What is the capital of France?")
    resp = await svc.chat(req)
    assert resp.status == ConversationStatus.SUCCESS
    assert resp.message == "The capital is Paris."
    assert resp.model == "llama3:8b"
    assert resp.total_tokens == 15
    assert resp.error is None


async def test_service_chat_populates_duration() -> None:
    svc = _make_service()
    resp = await svc.chat(ConversationRequest(message="Hello"))
    assert resp.duration_ms >= 0.0


async def test_service_chat_uses_provided_session_id() -> None:
    svc = _make_service()
    req = ConversationRequest(message="Hi", session_id="my-session")
    resp = await svc.chat(req)
    assert resp.session_id == "my-session"


async def test_service_chat_injects_explicit_history() -> None:
    """When history is provided, it should be included in the runtime call."""
    rt = _make_runtime()
    svc = ConversationService(runtime_manager=rt)
    req = ConversationRequest(
        message="What next?",
        history=[
            {"role": "user", "content": "Start"},
            {"role": "assistant", "content": "Started."},
        ],
    )
    await svc.chat(req)
    call_args = rt.chat.call_args[0][0]
    contents = [m.content for m in call_args.messages]
    assert "Start" in contents
    assert "Started." in contents


async def test_service_chat_retries_on_transient_error() -> None:
    rt = _make_runtime()
    call_count = 0

    async def flaky_chat(request: object) -> ChatResponse:
        nonlocal call_count
        call_count += 1
        if call_count < 2:
            raise RuntimeError("transient error")
        return ChatResponse(
            model="llama3:8b",
            message=Message(role="assistant", content="ok"),
            done=True,
        )

    rt.chat = flaky_chat
    svc = ConversationService(runtime_manager=rt, retry_delay=0.0)
    resp = await svc.chat(ConversationRequest(message="Hello"))
    assert resp.status == ConversationStatus.RETRIED
    assert resp.retries == 1
    assert resp.message == "ok"


async def test_service_chat_returns_error_after_all_retries() -> None:
    rt = _make_runtime()
    rt.chat = AsyncMock(side_effect=RuntimeError("always fails"))
    svc = ConversationService(
        runtime_manager=rt,
        max_retries=2,
        retry_delay=0.0,
    )
    resp = await svc.chat(ConversationRequest(message="Hello"))
    assert resp.status == ConversationStatus.ERROR
    assert "always fails" in (resp.error or "")


async def test_service_chat_returns_timeout_on_timeout() -> None:
    import asyncio

    rt = _make_runtime()
    rt.chat = AsyncMock(side_effect=asyncio.TimeoutError())
    svc = ConversationService(runtime_manager=rt)

    # Patch asyncio.wait_for to raise TimeoutError directly
    with patch("app.conversation.service.asyncio.wait_for",
               side_effect=asyncio.TimeoutError()):
        resp = await svc.chat(ConversationRequest(message="Hello", timeout=0.001))

    assert resp.status == ConversationStatus.TIMEOUT


async def test_service_stream_yields_chunks() -> None:
    svc = _make_service(reply="Hello World")
    chunks = []
    async for chunk in svc.stream(ConversationRequest(message="Hi")):
        chunks.append(chunk)
    assert len(chunks) >= 1
    assert chunks[-1].done is True
    full = "".join(c.delta for c in chunks)
    assert "Hello" in full
    assert "World" in full


async def test_service_stream_handles_runtime_error() -> None:
    rt = _make_runtime()
    rt.chat = AsyncMock(side_effect=RuntimeError("stream error"))
    svc = ConversationService(runtime_manager=rt)
    chunks = []
    async for chunk in svc.stream(ConversationRequest(message="Hi")):
        chunks.append(chunk)
    assert chunks[-1].done is True
    assert "error" in chunks[-1].metadata


async def test_service_list_models() -> None:
    svc = _make_service()
    models = await svc.list_models()
    assert "llama3:8b" in models


async def test_service_list_models_returns_empty_on_error() -> None:
    rt = _make_runtime()
    rt.get_runtime = MagicMock(side_effect=RuntimeError("no runtime"))
    svc = ConversationService(runtime_manager=rt)
    models = await svc.list_models()
    assert models == []


async def test_service_health_shape() -> None:
    svc = _make_service()
    h = await svc.health()
    assert h["status"] == "healthy"
    assert "default_model" in h
    assert "runtimes" in h
    assert "memory_enabled" in h


async def test_service_memory_save_and_load() -> None:
    """When memory is provided, context is persisted and reloaded."""
    # Use a simple in-memory dict as a fake provider
    store: dict[str, str] = {}

    memory = MagicMock()

    async def fake_set(key: str, value: str, **kwargs: object) -> None:
        store[key] = value

    async def fake_get(key: str, **kwargs: object) -> MagicMock | None:
        if key not in store:
            return None
        entry = MagicMock()
        entry.content = store[key]
        return entry

    memory.set = fake_set
    memory.get = fake_get
    memory.clear = AsyncMock()

    svc = ConversationService(
        runtime_manager=_make_runtime(reply="Paris"),
        memory_manager=memory,
    )
    session_id = str(uuid.uuid4())

    # First turn — saves context
    resp1 = await svc.chat(
        ConversationRequest(message="Capital of France?", session_id=session_id)
    )
    assert resp1.message == "Paris"

    # Second turn — loads saved context
    resp2 = await svc.chat(
        ConversationRequest(message="And Italy?", session_id=session_id)
    )
    assert resp2.session_id == session_id


async def test_service_clear_session() -> None:
    memory = MagicMock()
    memory.clear = AsyncMock()
    svc = ConversationService(
        runtime_manager=_make_runtime(),
        memory_manager=memory,
    )
    await svc.clear_session("s-123")
    memory.clear.assert_called_once()


# ─────────────────────────────────────────────────────────────────────────────
# Chat API endpoint tests
# ─────────────────────────────────────────────────────────────────────────────


def _make_mock_conversation_service(reply: str = "Test reply") -> MagicMock:
    """Return a MagicMock ConversationService wired for API tests."""
    svc = MagicMock()
    svc._default_model = "llama3:8b"  # noqa: SLF001

    svc.chat = AsyncMock(
        return_value=ConversationResponse(
            session_id=str(uuid.uuid4()),
            message=reply,
            model="llama3:8b",
            status=ConversationStatus.SUCCESS,
            prompt_tokens=10,
            response_tokens=5,
            total_tokens=15,
            duration_ms=42.0,
        )
    )

    async def _stream(request: object):  # type: ignore[override]
        yield StreamChunk(session_id="s1", delta="Test ", model="llama3:8b")
        yield StreamChunk(session_id="s1", delta="reply", model="llama3:8b", done=True)

    svc.stream = _stream
    svc.list_models = AsyncMock(return_value=["llama3:8b", "mistral:7b"])
    return svc


async def test_api_chat_returns_200() -> None:
    from httpx import ASGITransport, AsyncClient

    from app.main import app

    mock_svc = _make_mock_conversation_service()
    with patch("app.api.v1.chat._get_conversation_service", return_value=mock_svc):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post(
                "/api/v1/chat", json={"message": "Hello"}
            )

    assert response.status_code == 200
    data = response.json()
    assert data["message"] == "Test reply"
    assert data["status"] == "success"
    assert "session_id" in data


async def test_api_chat_missing_message_returns_422() -> None:
    from httpx import ASGITransport, AsyncClient

    from app.main import app

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post("/api/v1/chat", json={})

    assert response.status_code == 422


async def test_api_chat_blank_message_returns_422() -> None:
    from httpx import ASGITransport, AsyncClient

    from app.main import app

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/api/v1/chat", json={"message": "   "}
        )

    assert response.status_code == 422


async def test_api_chat_503_when_not_initialized() -> None:
    from fastapi import HTTPException
    from httpx import ASGITransport, AsyncClient

    from app.main import app

    def raise_503() -> None:
        raise HTTPException(status_code=503, detail="not ready")

    with patch(
        "app.api.v1.chat._get_conversation_service", side_effect=raise_503
    ):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post(
                "/api/v1/chat", json={"message": "Hello"}
            )

    assert response.status_code == 503


async def test_api_chat_with_session_id() -> None:
    from httpx import ASGITransport, AsyncClient

    from app.main import app

    mock_svc = _make_mock_conversation_service()
    session = str(uuid.uuid4())
    with patch("app.api.v1.chat._get_conversation_service", return_value=mock_svc):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post(
                "/api/v1/chat",
                json={"message": "Hi", "session_id": session},
            )

    assert response.status_code == 200
    # The mock always returns its own session_id, but the call should succeed
    assert response.json()["message"] == "Test reply"


async def test_api_chat_stream_returns_200_with_event_stream() -> None:
    from httpx import ASGITransport, AsyncClient

    from app.main import app

    mock_svc = _make_mock_conversation_service()
    with patch("app.api.v1.chat._get_conversation_service", return_value=mock_svc):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post(
                "/api/v1/chat/stream",
                json={"message": "Hello"},
            )

    assert response.status_code == 200
    assert "text/event-stream" in response.headers.get("content-type", "")


async def test_api_chat_stream_contains_data_events() -> None:
    from httpx import ASGITransport, AsyncClient

    from app.main import app

    mock_svc = _make_mock_conversation_service()
    with patch("app.api.v1.chat._get_conversation_service", return_value=mock_svc):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post(
                "/api/v1/chat/stream",
                json={"message": "Hello"},
            )

    body = response.text
    assert "data:" in body


async def test_api_models_returns_200() -> None:
    from httpx import ASGITransport, AsyncClient

    from app.main import app

    mock_svc = _make_mock_conversation_service()
    # Ensure list_models is an AsyncMock
    mock_svc.list_models = AsyncMock(return_value=["llama3:8b", "mistral:7b"])

    with patch("app.api.v1.chat._get_conversation_service", return_value=mock_svc):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.get("/api/v1/chat/models")

    assert response.status_code == 200
    data = response.json()
    assert "models" in data
    assert "total" in data
    assert "default_model" in data

    assert response.status_code == 200
    data = response.json()
    assert "models" in data
    assert "total" in data
    assert "default_model" in data


async def test_api_models_503_when_not_initialized() -> None:
    from fastapi import HTTPException
    from httpx import ASGITransport, AsyncClient

    from app.main import app

    def raise_503() -> None:
        raise HTTPException(status_code=503, detail="not ready")

    with patch("app.api.v1.chat._get_conversation_service", side_effect=raise_503):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.get("/api/v1/chat/models")

    assert response.status_code == 503
