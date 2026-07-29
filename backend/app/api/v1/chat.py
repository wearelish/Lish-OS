"""Chat API endpoints — /api/v1/chat

Exposes the ConversationService through the REST API.

Routes
------
POST /api/v1/chat           — single-turn chat (request / response)
POST /api/v1/chat/stream    — streaming chat (Server-Sent Events)
GET  /api/v1/chat/models    — list available models

All routes use the kernel-owned ConversationService via a FastAPI
dependency that performs a late import of the kernel singleton.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import StreamingResponse

from app.core.logging import get_logger
from app.schemas.conversation import (
    ChatRequest,
    ChatResponse,
    ModelsResponse,
)

router = APIRouter(prefix="/chat", tags=["chat"])
logger = get_logger(__name__)


# ── Dependency ────────────────────────────────────────────────────────────────


def _get_conversation_service() -> Any:
    """Return the kernel-owned ConversationService.

    Late-imports the kernel singleton to avoid circular imports at module
    load time, and guards against the kernel not yet being initialized.
    """
    from app.kernel import kernel

    if not kernel.is_initialized or kernel.conversation_service is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Conversation service is not yet initialized. Retry after startup.",
        )
    return kernel.conversation_service


# ── Helpers ───────────────────────────────────────────────────────────────────


def _build_conversation_request(body: ChatRequest) -> Any:
    """Map a ChatRequest schema to a ConversationRequest domain model."""
    import uuid

    from app.conversation.models import ConversationRequest

    return ConversationRequest(
        message=body.message,
        session_id=body.session_id or str(uuid.uuid4()),
        model=body.model,
        system_prompt=body.system_prompt,
        history=(
            [{"role": m.role, "content": m.content} for m in body.history]
            if body.history is not None
            else None
        ),
        temperature=body.temperature,
        max_tokens=body.max_tokens,
        stream=False,
        runtime_name=body.runtime_name,
        timeout=body.timeout,
        metadata=body.metadata,
    )


def _map_response(conv_resp: Any) -> ChatResponse:
    """Map a ConversationResponse domain model to a ChatResponse schema."""
    return ChatResponse(
        session_id=conv_resp.session_id,
        message=conv_resp.message,
        model=conv_resp.model,
        status=conv_resp.status.name.lower(),
        prompt_tokens=conv_resp.prompt_tokens,
        response_tokens=conv_resp.response_tokens,
        total_tokens=conv_resp.total_tokens,
        duration_ms=conv_resp.duration_ms,
        error=conv_resp.error,
        retries=conv_resp.retries,
        metadata=conv_resp.metadata,
    )


# ── Endpoints ─────────────────────────────────────────────────────────────────


@router.post(
    "",
    response_model=ChatResponse,
    summary="Chat with an AI model",
    response_description="The assistant's reply and conversation metadata.",
)
async def chat(body: ChatRequest) -> ChatResponse:
    """Send a message and receive a complete reply from the AI model.

    Maintains conversation history across turns using the ``session_id``.
    Omit ``session_id`` to start a new session; include it to continue
    an existing one.

    Returns 503 if the kernel is not yet initialized.
    Returns 200 even for model-level errors — check the ``status`` field.
    """
    svc = _get_conversation_service()
    request = _build_conversation_request(body)

    logger.debug(
        "chat request received",
        session_id=request.session_id,
        model=request.model,
    )

    conv_resp = await svc.chat(request)
    return _map_response(conv_resp)


@router.post(
    "/stream",
    summary="Stream a chat response",
    response_description="Server-Sent Events stream of response chunks.",
    response_class=StreamingResponse,
)
async def chat_stream(body: ChatRequest) -> StreamingResponse:
    """Stream an AI model's response token-by-token via Server-Sent Events.

    Each event is a JSON-encoded :class:`ChatStreamChunkSchema`.
    The stream ends with a chunk where ``done: true``.

    Returns 503 if the kernel is not yet initialized.
    """
    import json

    svc = _get_conversation_service()
    request = _build_conversation_request(body)
    # Override stream flag
    request.stream = True

    logger.debug(
        "chat stream request received",
        session_id=request.session_id,
    )

    async def event_generator() -> Any:
        async for chunk in svc.stream(request):
            data = json.dumps(
                {
                    "session_id": chunk.session_id,
                    "delta": chunk.delta,
                    "model": chunk.model,
                    "done": chunk.done,
                    "metadata": chunk.metadata,
                }
            )
            yield f"data: {data}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.get(
    "/models",
    response_model=ModelsResponse,
    summary="List available AI models",
    response_description="Models available on the configured runtime.",
)
async def list_models(runtime: str | None = None) -> ModelsResponse:
    """Return the AI model tags available on the configured runtime.

    Pass ``?runtime=ollama`` to query a specific named runtime.
    Returns an empty list if the runtime is unreachable.

    Returns 503 if the kernel is not yet initialized.
    """
    svc = _get_conversation_service()

    models = await svc.list_models(runtime_name=runtime)

    default_model = svc._default_model  # noqa: SLF001

    # Resolve the runtime name for the response
    from app.kernel import kernel as k

    runtime_name = runtime or (
        k.runtime_manager.default_runtime_name
        if k.is_initialized and k.runtime_manager
        else runtime
    )

    logger.debug("models listed", count=len(models), runtime=runtime_name)

    return ModelsResponse(
        models=models,
        default_model=default_model,
        runtime=runtime_name,
        total=len(models),
    )
