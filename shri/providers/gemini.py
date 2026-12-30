"""Gemini API provider adapter via google-genai (lazy-imported, paid_api)."""

from __future__ import annotations

import importlib.util
from collections.abc import AsyncIterator

from shri.core.errors import ErrorCode
from shri.core.models import (
    ProviderCapability,
    ProviderCompletedEvent,
    ProviderEvent,
    ProviderFailedEvent,
    ProviderRequest,
    TextDeltaEvent,
)
from shri.security.credentials import CredentialVault, CredentialVaultError


class GeminiApiProvider:
    """User-managed Gemini API key adapter (requires explicit paid_api_enabled)."""

    SECRET_KEY = "gemini_api_key"
    AVAILABLE_MODELS = ("gemini-2.5-flash", "gemini-2.5-pro", "gemini-2.0-flash")

    def __init__(
        self,
        vault: CredentialVault,
        *,
        model_id: str = "gemini-2.5-flash",
        paid_api_enabled: bool = False,
    ) -> None:
        self._vault = vault
        self._model_id = model_id
        self._paid_api_enabled = paid_api_enabled

    @property
    def model_id(self) -> str:
        return self._model_id

    def set_model(self, model_id: str) -> None:
        """Select the model ID for Gemini API requests."""
        if model_id.strip():
            self._model_id = model_id.strip()

    def set_paid_api_enabled(self, enabled: bool) -> None:
        """Enable or disable paid Gemini API usage at runtime."""
        self._paid_api_enabled = enabled

    @property
    def capabilities(self) -> ProviderCapability:
        return ProviderCapability(
            provider_id="gemini",
            text=True,
            image=True,
            tools=True,
            native_audio=False,
            offline=False,
            billing_type="paid_api",
        )

    async def health(self) -> tuple[bool, str]:
        if not self._paid_api_enabled:
            return False, "paid_api_disabled"
        if importlib.util.find_spec("google.genai") is None:
            return False, "google_genai_not_installed"
        try:
            key = self._vault.get_secret(self.SECRET_KEY)
        except CredentialVaultError as exc:
            return False, f"vault_unavailable:{type(exc).__name__}"
        if not key:
            return False, "api_key_missing"
        return True, f"ready:{self._model_id}"

    async def stream_reply(self, request: ProviderRequest) -> AsyncIterator[ProviderEvent]:
        if request.cancellation.is_cancelled:
            yield ProviderFailedEvent(
                request_id=request.request_id,
                code=ErrorCode.CANCELLED,
                message="Request cancelled.",
            )
            return
        if not self._paid_api_enabled:
            yield ProviderFailedEvent(
                request_id=request.request_id,
                code=ErrorCode.PERMISSION_DENIED,
                message="Gemini API is disabled (paid_api_enabled=false).",
            )
            return
        ok, detail = await self.health()
        if not ok:
            yield ProviderFailedEvent(
                request_id=request.request_id,
                code=ErrorCode.PROVIDER_UNAVAILABLE,
                message=f"Gemini unavailable ({detail}).",
            )
            return

        import google.genai as genai  # lazy import

        api_key = self._vault.get_secret(self.SECRET_KEY)
        try:
            client = genai.Client(api_key=api_key)
            response = client.models.generate_content(
                model=self._model_id,
                contents=request.context_text,
            )
            text = response.text or ""
        except Exception as exc:
            msg = str(exc).lower()
            code = (
                ErrorCode.QUOTA_EXCEEDED
                if "quota" in msg or "429" in msg
                else ErrorCode.PROVIDER_UNAVAILABLE
            )
            yield ProviderFailedEvent(
                request_id=request.request_id,
                code=code,
                message=f"Gemini error ({code}).",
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
