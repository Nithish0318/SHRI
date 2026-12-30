"""OpenAI API-key provider adapter (distinct from ChatGPT subscription)."""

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


class OpenAiApiProvider:
    """OpenAI API-key adapter with separate billing (paid_api)."""

    SECRET_KEY = "openai_api_key"
    AVAILABLE_MODELS = (
        "gpt-6-luna",
        "gpt-6.2-sol",
        "gpt-6.3-astra",
        "gpt-4o-mini",
        "gpt-4o",
    )

    def __init__(
        self,
        vault: CredentialVault,
        *,
        model_id: str = "gpt-4o-mini",
        paid_api_enabled: bool = False,
    ) -> None:
        self._vault = vault
        self._model_id = model_id
        self._paid_api_enabled = paid_api_enabled

    @property
    def model_id(self) -> str:
        return self._model_id

    def set_model(self, model_id: str) -> None:
        """Select the model ID for OpenAI API requests."""
        if model_id.strip():
            self._model_id = model_id.strip()

    def set_paid_api_enabled(self, enabled: bool) -> None:
        """Enable or disable paid OpenAI API usage at runtime."""
        self._paid_api_enabled = enabled

    @property
    def capabilities(self) -> ProviderCapability:
        return ProviderCapability(
            provider_id="openai",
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
        if importlib.util.find_spec("openai") is None:
            return False, "openai_sdk_not_installed"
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
                message="OpenAI API is disabled (paid_api_enabled=false).",
            )
            return
        ok, detail = await self.health()
        if not ok:
            yield ProviderFailedEvent(
                request_id=request.request_id,
                code=ErrorCode.PROVIDER_UNAVAILABLE,
                message=f"OpenAI unavailable ({detail}).",
            )
            return

        from openai import OpenAI  # lazy import

        api_key = self._vault.get_secret(self.SECRET_KEY)
        try:
            client = OpenAI(api_key=api_key)
            resp = client.responses.create(
                model=self._model_id,
                input=request.context_text,
            )
            text = resp.output_text or ""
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
                message=f"OpenAI error ({code}).",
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
