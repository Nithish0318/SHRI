"""Opt-in Gemini Live native audio adapter (disabled unless explicitly enabled)."""

from __future__ import annotations

from dataclasses import dataclass

from shri.core.models import ProviderCapability


@dataclass(slots=True)
class GeminiLiveSession:
    """Manages opt-in Gemini Live streaming with inactivity timeout."""

    enabled: bool = False
    inactivity_timeout_seconds: float = 120.0
    connected: bool = False
    _last_activity_monotonic: float = 0.0

    @property
    def capabilities(self) -> ProviderCapability:
        return ProviderCapability(
            provider_id="gemini_live",
            text=True,
            image=False,
            tools=False,
            native_audio=True,
            offline=False,
            billing_type="paid_api",
        )

    def connect(self, monotonic_time: float, *, disclosed_to_user: bool) -> tuple[bool, str]:
        if not self.enabled:
            return False, "gemini_live_disabled"
        if not disclosed_to_user:
            return False, "live_streaming_disclosure_required"
        self.connected = True
        self._last_activity_monotonic = monotonic_time
        return True, "connected"

    def check_inactivity(self, monotonic_time: float) -> bool:
        """Disconnect automatically after configurable inactivity."""
        if (
            self.connected
            and (monotonic_time - self._last_activity_monotonic) >= self.inactivity_timeout_seconds
        ):
            self.disconnect()
            return True
        return False

    def disconnect(self) -> None:
        self.connected = False
