"""Local deterministic and loopback Ollama intelligence providers."""

from __future__ import annotations

import json
import urllib.request
from collections.abc import AsyncIterator

import psutil

from shri.core.errors import ErrorCode
from shri.core.models import (
    ProviderCapability,
    ProviderCompletedEvent,
    ProviderEvent,
    ProviderFailedEvent,
    ProviderRequest,
    TextDeltaEvent,
)


class LocalCommandsProvider:
    """Offline deterministic provider (no LLM reasoning)."""

    @property
    def capabilities(self) -> ProviderCapability:
        return ProviderCapability(
            provider_id="local_commands",
            text=True,
            image=False,
            tools=False,
            native_audio=False,
            offline=True,
            billing_type="free_local",
        )

    async def health(self) -> tuple[bool, str]:
        return True, "local_commands_ready"

    async def stream_reply(self, request: ProviderRequest) -> AsyncIterator[ProviderEvent]:
        if request.cancellation.is_cancelled:
            yield ProviderFailedEvent(
                request_id=request.request_id,
                code=ErrorCode.CANCELLED,
                message="Request cancelled.",
            )
            return
        msg = (
            "Local-only mode: reasoning model unavailable. "
            "Use local commands like 'open calculator', 'time', 'status', 'note', or 'remind'."
        )
        yield TextDeltaEvent(request_id=request.request_id, delta=msg)
        yield ProviderCompletedEvent(request_id=request.request_id, full_text=msg)

    async def cancel(self, request_id: str) -> None:
        return None

    async def close(self) -> None:
        return None


class OllamaLocalProvider:
    """Loopback-only local model adapter (discovers installed models, never downloads)."""

    def __init__(self, base_url: str = "http://127.0.0.1:11434", min_ram_gb: float = 4.0) -> None:
        self._base_url = base_url.rstrip("/")
        self._min_ram_gb = min_ram_gb
        self._model_id: str | None = None

    def set_model(self, model_id: str) -> None:
        """Select the preferred local Ollama model name."""
        if model_id.strip():
            self._model_id = model_id.strip()

    @property
    def capabilities(self) -> ProviderCapability:
        return ProviderCapability(
            provider_id="ollama",
            text=True,
            image=False,
            tools=False,
            native_audio=False,
            offline=True,
            billing_type="free_local",
        )

    def discover_models(self) -> list[str]:
        """Query local Ollama loopback tags endpoint without downloading anything."""
        req = urllib.request.Request(f"{self._base_url}/api/tags", method="GET")
        with urllib.request.urlopen(req, timeout=2.0) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        models = payload.get("models", [])
        return [str(m["name"]) for m in models if isinstance(m, dict) and "name" in m]

    async def health(self) -> tuple[bool, str]:
        avail_gb = psutil.virtual_memory().available / (1024**3)
        if avail_gb < self._min_ram_gb:
            return False, f"insufficient_ram:{avail_gb:.1f}GB"
        try:
            models = self.discover_models()
        except (OSError, ValueError):
            return False, "ollama_not_running"
        if not models:
            return False, "no_local_models_installed"
        return True, f"models={','.join(models[:3])}"

    async def stream_reply(self, request: ProviderRequest) -> AsyncIterator[ProviderEvent]:
        if request.cancellation.is_cancelled:
            yield ProviderFailedEvent(
                request_id=request.request_id,
                code=ErrorCode.CANCELLED,
                message="Request cancelled.",
            )
            return
        if request.approved_image is not None:
            yield ProviderFailedEvent(
                request_id=request.request_id,
                code=ErrorCode.VALIDATION_FAILED,
                message="Selected local model does not support images.",
            )
            return
        ok, detail = await self.health()
        if not ok:
            yield ProviderFailedEvent(
                request_id=request.request_id,
                code=ErrorCode.PROVIDER_UNAVAILABLE,
                message=f"Local reasoning unavailable ({detail}).",
            )
            return
        models = self.discover_models()
        chosen = self._model_id if self._model_id in models else models[0]
        body = json.dumps(
            {"model": chosen, "prompt": request.context_text, "stream": False}
        ).encode("utf-8")
        req = urllib.request.Request(
            f"{self._base_url}/api/generate",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=30.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            text = str(data.get("response", ""))
        except Exception as exc:
            yield ProviderFailedEvent(
                request_id=request.request_id,
                code=ErrorCode.PROVIDER_UNAVAILABLE,
                message=f"Ollama request failed ({type(exc).__name__}).",
            )
            return
        if request.cancellation.is_cancelled:
            yield ProviderFailedEvent(
                request_id=request.request_id,
                code=ErrorCode.CANCELLED,
                message="Request cancelled.",
            )
            return
        yield TextDeltaEvent(request_id=request.request_id, delta=text)
        yield ProviderCompletedEvent(request_id=request.request_id, full_text=text)

    async def cancel(self, request_id: str) -> None:
        return None

    async def close(self) -> None:
        return None
