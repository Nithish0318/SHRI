"""Provider registry with positive capability checks."""

from __future__ import annotations

from shri.core.errors import ErrorCode, ShriError
from shri.core.ports import IntelligenceProvider


class ProviderRegistry:
    """Central registry of available intelligence providers."""

    def __init__(self) -> None:
        self._providers: dict[str, IntelligenceProvider] = {}

    def register(self, provider: IntelligenceProvider) -> None:
        pid = provider.capabilities.provider_id
        self._providers[pid] = provider

    def get(self, provider_id: str) -> IntelligenceProvider:
        provider = self._providers.get(provider_id)
        if provider is None:
            raise ShriError(
                ErrorCode.PROVIDER_UNAVAILABLE,
                f"Provider '{provider_id}' is not registered.",
            )
        return provider

    def list_ids(self) -> tuple[str, ...]:
        return tuple(sorted(self._providers.keys()))

    def supports(
        self,
        provider_id: str,
        *,
        require_image: bool = False,
        require_tools: bool = False,
        require_native_audio: bool = False,
        require_offline: bool = False,
    ) -> tuple[bool, str]:
        """Positive capability check for a registered provider."""
        provider = self._providers.get(provider_id)
        if provider is None:
            return False, "provider_not_registered"
        caps = provider.capabilities
        if require_image and not caps.image:
            return False, "image_unsupported"
        if require_tools and not caps.tools:
            return False, "tools_unsupported"
        if require_native_audio and not caps.native_audio:
            return False, "native_audio_unsupported"
        if require_offline and not caps.offline:
            return False, "offline_unsupported"
        return True, "ok"
