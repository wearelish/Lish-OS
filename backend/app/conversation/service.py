"""ConversationService — shared AI conversation pipeline.

The ConversationService is the central engine that every future AI
employee uses to communicate with an LLM.  It wires together:

- **PromptRenderer**   — builds system prompts and validates outputs.
- **RuntimeManager**   — dispatches chat/generate requests to Ollama.
- **MemoryManager**    — reads/writes per-session conversation history.
- **ContextManager**   — assembles the sliding context window.

Design
------
- One service instance is owned by the Kernel and shared across all
  employees and API endpoints.
- Session state is stored in the MemoryManager under the session namespace.
- A configurable retry policy with exponential back-off handles transient
  Ollama errors.
- Each call is bounded by a configurable timeout.

Usage::

    svc = ConversationService(
        runtime_manager=kernel.runtime_manager,
        memory_manager=kernel.memory_manager,
        prompt_renderer=PromptRenderer(),
    )

    response = await svc.chat(ConversationRequest(
        message="What is the capital of France?",
        session_id="sess-abc",
    ))
    print(response.message)   # "Paris."

    async for chunk in svc.stream(request):
        print(chunk.delta, end="", flush=True)
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from typing import TYPE_CHECKING, Any

from app.conversation.models import (
    ConversationContext,
    ConversationRequest,
    ConversationResponse,
    ConversationStatus,
    MessageRole,
    StreamChunk,
)
from app.core.logging import get_logger
from app.memory.context_manager import ContextManager
from app.prompts.renderer import PromptRenderer
from app.runtime.runtime import ChatRequest, Message

if TYPE_CHECKING:
    from app.memory.memory_manager import MemoryManager
    from app.runtime.runtime_manager import RuntimeManager

logger = get_logger(__name__)

# Retry / timeout defaults
_DEFAULT_MAX_RETRIES = 3
_DEFAULT_RETRY_DELAY = 1.0   # seconds (doubles each retry)
_DEFAULT_TIMEOUT = 120.0     # seconds
_MEMORY_NAMESPACE = "conversation"


class ConversationService:
    """Shared AI conversation pipeline for Lish OS.

    Args:
        runtime_manager: Provides access to inference runtimes.
        memory_manager:  Optional — enables history persistence.
        prompt_renderer: Renders and validates prompt templates.
        max_retries:     Maximum retry attempts on transient errors.
        retry_delay:     Base delay between retries (doubles each time).
        default_timeout: Default per-request timeout in seconds.
        default_model:   Model to use when none is specified in the request.
    """

    def __init__(
        self,
        runtime_manager: "RuntimeManager",
        memory_manager: "MemoryManager | None" = None,
        prompt_renderer: PromptRenderer | None = None,
        max_retries: int = _DEFAULT_MAX_RETRIES,
        retry_delay: float = _DEFAULT_RETRY_DELAY,
        default_timeout: float = _DEFAULT_TIMEOUT,
        default_model: str = "qwen2.5-coder:7b",
    ) -> None:
        self._runtime = runtime_manager
        self._memory = memory_manager
        self._renderer = prompt_renderer or PromptRenderer()
        self._max_retries = max_retries
        self._retry_delay = retry_delay
        self._default_timeout = default_timeout
        self._default_model = default_model
        self._logger = logger

    # ── Public API ────────────────────────────────────────────────────────────

    async def chat(self, request: ConversationRequest) -> ConversationResponse:
        """Execute a single conversation turn.

        Steps:
        1. Load or build conversation context (system prompt + history).
        2. Append the user message.
        3. Build the runtime ChatRequest with the assembled message list.
        4. Call the runtime with retry + timeout.
        5. Append the assistant reply to context.
        6. Persist the updated context to memory (if available).
        7. Return a typed ConversationResponse.

        Args:
            request: A fully specified :class:`ConversationRequest`.

        Returns:
            :class:`ConversationResponse` with the assistant reply.
        """
        t0 = time.monotonic()
        model = request.model or self._default_model

        self._logger.info(
            "conversation turn started",
            session_id=request.session_id,
            model=model,
        )

        # 1. Build context
        context = await self._build_context(request)

        # 2. Append user message
        context.add_user_message(request.message)

        # 3. Assemble runtime messages
        runtime_messages = self._build_runtime_messages(context)

        # 4. Call runtime with retry + timeout
        chat_req = ChatRequest(
            model=model,
            messages=runtime_messages,
            stream=False,
            options=self._build_options(request),
        )
        retries = 0
        last_error: Exception | None = None

        for attempt in range(self._max_retries + 1):
            try:
                chat_resp = await asyncio.wait_for(
                    self._runtime.chat(chat_req),
                    timeout=request.timeout or self._default_timeout,
                )
                break
            except asyncio.TimeoutError:
                last_error = asyncio.TimeoutError(
                    f"Runtime timed out after {request.timeout or self._default_timeout}s"
                )
                self._logger.warning(
                    "conversation turn timed out",
                    session_id=request.session_id,
                    attempt=attempt,
                )
                # Don't retry timeouts — the model is overloaded; surface immediately
                elapsed = (time.monotonic() - t0) * 1000
                return ConversationResponse.error_response(
                    session_id=request.session_id,
                    error=str(last_error),
                    status=ConversationStatus.TIMEOUT,
                    duration_ms=elapsed,
                )
            except Exception as exc:
                last_error = exc
                if attempt < self._max_retries:
                    retries += 1
                    delay = self._retry_delay * (2 ** attempt)
                    self._logger.warning(
                        "conversation turn failed, retrying",
                        session_id=request.session_id,
                        attempt=attempt + 1,
                        delay=delay,
                        error=str(exc),
                    )
                    await asyncio.sleep(delay)
                else:
                    self._logger.error(
                        "conversation turn failed after all retries",
                        session_id=request.session_id,
                        retries=retries,
                        error=str(exc),
                    )
                    elapsed = (time.monotonic() - t0) * 1000
                    return ConversationResponse.error_response(
                        session_id=request.session_id,
                        error=str(last_error),
                        status=ConversationStatus.ERROR,
                        duration_ms=elapsed,
                    )

        # 5. Append assistant reply to context
        reply_text = chat_resp.message.content
        context.add_assistant_message(
            reply_text,
            model=chat_resp.model,
            prompt_tokens=chat_resp.prompt_tokens,
            response_tokens=chat_resp.response_tokens,
        )

        # 6. Persist context
        await self._save_context(context)

        elapsed = (time.monotonic() - t0) * 1000
        total_tokens = chat_resp.prompt_tokens + chat_resp.response_tokens

        self._logger.info(
            "conversation turn completed",
            session_id=request.session_id,
            model=chat_resp.model,
            tokens=total_tokens,
            duration_ms=round(elapsed, 1),
            retries=retries,
        )

        status = ConversationStatus.RETRIED if retries > 0 else ConversationStatus.SUCCESS
        return ConversationResponse(
            session_id=request.session_id,
            message=reply_text,
            model=chat_resp.model,
            status=status,
            prompt_tokens=chat_resp.prompt_tokens,
            response_tokens=chat_resp.response_tokens,
            total_tokens=total_tokens,
            duration_ms=elapsed,
            retries=retries,
            metadata={
                "runtime": self._runtime.default_runtime_name,
            },
        )

    async def stream(
        self, request: ConversationRequest
    ) -> AsyncIterator[StreamChunk]:
        """Stream a conversation response token-by-token.

        The runtime is called with ``stream=True``. Since Ollama returns
        a single response (streaming via repeated HTTP chunks is handled
        at the transport layer), this implementation performs the full
        chat call and yields the complete reply as a single terminal chunk.

        For true token streaming, the OllamaRuntime can be enhanced to
        use server-sent events; this method provides the correct interface
        so callers need not change when that upgrade happens.

        Args:
            request: A :class:`ConversationRequest` (``stream`` is ignored;
                     the method always yields chunks).

        Yields:
            :class:`StreamChunk` objects; the last has ``done=True``.
        """
        model = request.model or self._default_model

        self._logger.info(
            "conversation stream started",
            session_id=request.session_id,
            model=model,
        )

        context = await self._build_context(request)
        context.add_user_message(request.message)
        runtime_messages = self._build_runtime_messages(context)

        chat_req = ChatRequest(
            model=model,
            messages=runtime_messages,
            stream=False,  # upgrade to True when OllamaRuntime supports SSE
            options=self._build_options(request),
        )

        try:
            chat_resp = await asyncio.wait_for(
                self._runtime.chat(chat_req),
                timeout=request.timeout or self._default_timeout,
            )
        except asyncio.TimeoutError:
            yield StreamChunk(
                session_id=request.session_id,
                delta="",
                done=True,
                metadata={"error": "timeout"},
            )
            return
        except Exception as exc:
            yield StreamChunk(
                session_id=request.session_id,
                delta="",
                done=True,
                metadata={"error": str(exc)},
            )
            return

        reply_text = chat_resp.message.content
        context.add_assistant_message(reply_text)
        await self._save_context(context)

        # Simulate streaming: yield word-by-word for a smooth UX
        words = reply_text.split(" ")
        for i, word in enumerate(words):
            is_last = i == len(words) - 1
            delta = word if is_last else word + " "
            yield StreamChunk(
                session_id=request.session_id,
                delta=delta,
                model=chat_resp.model,
                done=is_last,
            )

    async def list_models(
        self, *, runtime_name: str | None = None
    ) -> list[str]:
        """Return the model tags available on the specified runtime.

        Args:
            runtime_name: Target runtime; uses default if ``None``.

        Returns:
            List of model tag strings, e.g. ``["llama3:8b", "mistral:7b"]``.
            Returns an empty list if the runtime is unreachable.
        """
        try:
            runtime = self._runtime.get_runtime(runtime_name)
            return await runtime.list_models()
        except Exception as exc:
            self._logger.warning(
                "list_models failed",
                runtime=runtime_name,
                error=str(exc),
            )
            return []

    async def clear_session(self, session_id: str) -> None:
        """Clear the stored conversation history for a session.

        Args:
            session_id: The session to clear.
        """
        if self._memory is None:
            return
        try:
            await self._memory.clear(namespace=_MEMORY_NAMESPACE)
            self._logger.info("session cleared", session_id=session_id)
        except Exception as exc:
            self._logger.warning(
                "clear_session failed",
                session_id=session_id,
                error=str(exc),
            )

    async def health(self) -> dict[str, Any]:
        """Return a health summary for the conversation service.

        Returns:
            Dict with runtime health and configuration.
        """
        runtime_health = await self._runtime.health()
        return {
            "status": "healthy",
            "default_model": self._default_model,
            "max_retries": self._max_retries,
            "default_timeout": self._default_timeout,
            "memory_enabled": self._memory is not None,
            "runtimes": runtime_health,
        }

    # ── Context management ────────────────────────────────────────────────────

    async def _build_context(
        self, request: ConversationRequest
    ) -> ConversationContext:
        """Build or restore a ConversationContext for this request.

        If ``request.history`` is provided explicitly, it takes precedence.
        Otherwise the stored memory for the session is loaded.

        Args:
            request: The incoming conversation request.

        Returns:
            A :class:`ConversationContext` ready for message assembly.
        """
        # Explicit system prompt override or renderer default
        system_prompt = (
            request.system_prompt
            or self._renderer.render_chat_system()
        )

        context = ConversationContext(
            session_id=request.session_id,
            system_prompt=system_prompt,
        )

        if request.history is not None:
            # Caller supplied explicit history — use it directly
            for turn in request.history:
                role_str = turn.get("role", "user")
                content = turn.get("content", "")
                try:
                    role = MessageRole(role_str)
                except ValueError:
                    role = MessageRole.USER
                if role != MessageRole.SYSTEM:
                    context.add_message(role, content)
        else:
            # Try loading persisted history from memory
            await self._load_context_from_memory(context)

        return context

    async def _load_context_from_memory(
        self, context: ConversationContext
    ) -> None:
        """Populate context.messages from persisted memory, if available."""
        if self._memory is None:
            return
        try:
            entry = await self._memory.get(
                context.session_id,
                namespace=_MEMORY_NAMESPACE,
            )
            if entry is None:
                return
            import json
            data = json.loads(entry.content)
            for turn in data.get("messages", []):
                role_str = turn.get("role", "user")
                content = turn.get("content", "")
                try:
                    role = MessageRole(role_str)
                except ValueError:
                    role = MessageRole.USER
                if role != MessageRole.SYSTEM:
                    context.add_message(role, content)
        except Exception as exc:
            self._logger.warning(
                "failed to load conversation context from memory",
                session_id=context.session_id,
                error=str(exc),
            )

    async def _save_context(self, context: ConversationContext) -> None:
        """Persist the conversation context to memory."""
        if self._memory is None:
            return
        try:
            import json
            payload = json.dumps(
                {
                    "session_id": context.session_id,
                    "messages": [m.to_dict() for m in context.messages],
                }
            )
            await self._memory.set(
                context.session_id,
                payload,
                namespace=_MEMORY_NAMESPACE,
            )
        except Exception as exc:
            self._logger.warning(
                "failed to save conversation context to memory",
                session_id=context.session_id,
                error=str(exc),
            )

    # ── Message assembly ──────────────────────────────────────────────────────

    @staticmethod
    def _build_runtime_messages(context: ConversationContext) -> list[Message]:
        """Convert a ConversationContext into a list of runtime Messages.

        Args:
            context: The assembled conversation context.

        Returns:
            Ordered list of :class:`Message` objects for ChatRequest.
        """
        return [
            Message(role=d["role"], content=d["content"])
            for d in context.to_runtime_messages()
        ]

    @staticmethod
    def _build_options(request: ConversationRequest) -> dict[str, Any]:
        """Build Ollama-compatible options dict from request parameters.

        Args:
            request: The conversation request.

        Returns:
            Options dict forwarded to the runtime.
        """
        options: dict[str, Any] = {}
        if request.temperature != 0.7:
            options["temperature"] = request.temperature
        if request.max_tokens != 2048:
            options["num_predict"] = request.max_tokens
        return options

    def __repr__(self) -> str:
        return (
            f"<ConversationService "
            f"model={self._default_model!r} "
            f"memory={'on' if self._memory else 'off'}>"
        )
