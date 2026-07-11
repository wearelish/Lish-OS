"""OllamaRuntime — concrete BaseRuntime implementation for Ollama.

Ollama is the default local LLM runtime for Lish OS.  This module
implements the full BaseRuntime interface against the Ollama HTTP API.

Sprint 3: ``generate()`` and ``chat()`` perform real HTTP calls via
``httpx``.  ``list_models()`` and ``health()`` are fully implemented.

API reference: https://github.com/ollama/ollama/blob/main/docs/api.md

Environment
-----------
The base URL is read from ``Settings.ollama_base_url`` by default but
can be overridden at construction time for testing.
"""

from __future__ import annotations

import time
from typing import Any

import httpx

from app.core.config import get_settings
from app.core.logging import get_logger
from app.runtime.runtime import (
    BaseRuntime,
    ChatRequest,
    ChatResponse,
    GenerateRequest,
    GenerateResponse,
    Message,
)

logger = get_logger(__name__)

# Default timeout for Ollama API calls (seconds).
# Generation can be slow for large models on CPU.
_DEFAULT_TIMEOUT = httpx.Timeout(connect=5.0, read=120.0, write=10.0, pool=5.0)


class OllamaRuntime(BaseRuntime):
    """Inference runtime backed by a local Ollama instance.

    Args:
        base_url: Override the Ollama base URL.  Defaults to the value
                  from application settings (``OLLAMA_BASE_URL``).
        timeout:  Override the default httpx timeout.
    """

    runtime_name: str = "ollama"
    runtime_version: str = "1.0.0"

    def __init__(
        self,
        base_url: str | None = None,
        timeout: httpx.Timeout | None = None,
    ) -> None:
        settings = get_settings()
        self._base_url = (base_url or settings.ollama_base_url).rstrip("/")
        self._timeout = timeout or _DEFAULT_TIMEOUT
        self._client: httpx.AsyncClient | None = None

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    async def initialize(self) -> None:
        """Create the shared httpx client and verify Ollama is reachable.

        A failed health-check logs a warning but does not raise — Ollama
        may become available after the application has started.
        """
        self._client = httpx.AsyncClient(
            base_url=self._base_url,
            timeout=self._timeout,
            headers={"Content-Type": "application/json"},
        )
        logger.info("ollama runtime initializing", base_url=self._base_url)

        # Probe — log warning if unreachable, don't fail startup
        reachable = await self._probe()
        if reachable:
            logger.info("ollama runtime ready", base_url=self._base_url)
        else:
            logger.warning(
                "ollama is not reachable at startup — will retry on first use",
                base_url=self._base_url,
            )

    async def shutdown(self) -> None:
        """Close the httpx client and release connections."""
        if self._client is not None:
            await self._client.aclose()
            self._client = None
        logger.info("ollama runtime shut down")

    # ── Inference ─────────────────────────────────────────────────────────────

    async def generate(self, request: GenerateRequest) -> GenerateResponse:
        """Call POST /api/generate for single-turn text generation.

        Args:
            request: Fully specified :class:`GenerateRequest`.

        Returns:
            :class:`GenerateResponse` populated from the Ollama response.

        Raises:
            RuntimeError: If Ollama returns a non-2xx status.
            httpx.HTTPError: On network-level errors.
        """
        self._require_client()
        assert self._client is not None

        payload: dict[str, Any] = {
            "model": request.model,
            "prompt": request.prompt,
            "stream": False,
        }
        if request.options:
            payload["options"] = request.options

        t0 = time.perf_counter()
        try:
            resp = await self._client.post("/api/generate", json=payload)
            resp.raise_for_status()
        except httpx.HTTPStatusError as exc:
            raise RuntimeError(
                f"Ollama /api/generate failed: {exc.response.status_code} "
                f"{exc.response.text}"
            ) from exc

        data = resp.json()
        duration_ms = (time.perf_counter() - t0) * 1000

        logger.debug(
            "ollama generate completed",
            model=request.model,
            duration_ms=round(duration_ms, 1),
        )
        return GenerateResponse(
            model=data.get("model", request.model),
            response=data.get("response", ""),
            done=data.get("done", True),
            prompt_tokens=data.get("prompt_eval_count", 0),
            response_tokens=data.get("eval_count", 0),
            duration_ms=duration_ms,
            metadata=data,
        )

    async def chat(self, request: ChatRequest) -> ChatResponse:
        """Call POST /api/chat for multi-turn conversation.

        Args:
            request: :class:`ChatRequest` with ordered message history.

        Returns:
            :class:`ChatResponse` with the assistant's reply message.

        Raises:
            RuntimeError: If Ollama returns a non-2xx status.
            httpx.HTTPError: On network-level errors.
        """
        self._require_client()
        assert self._client is not None

        payload: dict[str, Any] = {
            "model": request.model,
            "messages": [m.to_dict() for m in request.messages],
            "stream": False,
        }
        if request.options:
            payload["options"] = request.options

        t0 = time.perf_counter()
        try:
            resp = await self._client.post("/api/chat", json=payload)
            resp.raise_for_status()
        except httpx.HTTPStatusError as exc:
            raise RuntimeError(
                f"Ollama /api/chat failed: {exc.response.status_code} "
                f"{exc.response.text}"
            ) from exc

        data = resp.json()
        duration_ms = (time.perf_counter() - t0) * 1000

        raw_msg = data.get("message", {})
        reply = Message(
            role=raw_msg.get("role", "assistant"),
            content=raw_msg.get("content", ""),
        )

        logger.debug(
            "ollama chat completed",
            model=request.model,
            duration_ms=round(duration_ms, 1),
        )
        return ChatResponse(
            model=data.get("model", request.model),
            message=reply,
            done=data.get("done", True),
            prompt_tokens=data.get("prompt_eval_count", 0),
            response_tokens=data.get("eval_count", 0),
            duration_ms=duration_ms,
            metadata=data,
        )

    # ── Introspection ─────────────────────────────────────────────────────────

    async def list_models(self) -> list[str]:
        """Return the tags of all models available in this Ollama instance.

        Returns:
            List of model tag strings, e.g. ``["llama3:8b", "mistral:7b"]``.
            Returns an empty list if Ollama is unreachable.
        """
        if self._client is None:
            return []
        try:
            resp = await self._client.get("/api/tags")
            resp.raise_for_status()
            data = resp.json()
            return [m["name"] for m in data.get("models", [])]
        except Exception as exc:
            logger.warning("ollama list_models failed", error=str(exc))
            return []

    async def health(self) -> dict[str, Any]:
        """Probe Ollama and return a structured health dict.

        Returns:
            ``{"status": "healthy"|"unhealthy", "runtime": "ollama",
               "base_url": ..., "models": [...]}``
        """
        reachable = await self._probe()
        models: list[str] = []
        if reachable:
            models = await self.list_models()

        return {
            "status": "healthy" if reachable else "unhealthy",
            "runtime": self.runtime_name,
            "base_url": self._base_url,
            "models": models,
        }

    # ── Private helpers ───────────────────────────────────────────────────────

    async def _probe(self) -> bool:
        """Send a lightweight GET / to verify Ollama is responding.

        Returns:
            ``True`` if Ollama responds with 2xx, ``False`` otherwise.
        """
        if self._client is None:
            return False
        try:
            resp = await self._client.get(
                "/",
                timeout=httpx.Timeout(connect=3.0, read=5.0, write=3.0, pool=3.0),
            )
            return resp.is_success
        except Exception:
            return False

    def _require_client(self) -> None:
        """Raise if the httpx client has not been initialised."""
        if self._client is None:
            raise RuntimeError(
                "OllamaRuntime has not been initialised. "
                "Call RuntimeManager.initialize() (via Kernel.initialize()) first."
            )
