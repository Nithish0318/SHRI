"""Optional local wake word & VAD contract with cooldown and mute enforcement."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


class WakeWordDetector(Protocol):
    """Local wake detector contract (e.g. openWakeWord); idle audio stays local."""

    def detect(self, float_samples_16k: list[float], *, sensitivity: float) -> bool: ...


@dataclass(slots=True)
class WakeGate:
    """Enforces mute, sensitivity, and wake cooldown; wake never approves tools."""

    enabled: bool = False
    microphone_muted: bool = True
    sensitivity: float = 0.5
    cooldown_seconds: float = 3.0
    _last_wake_time: float | None = None

    def process_frame(
        self,
        detector: WakeWordDetector,
        samples_16k: list[float],
        monotonic_time: float,
    ) -> bool:
        if not self.enabled or self.microphone_muted:
            return False
        if (
            self._last_wake_time is not None
            and (monotonic_time - self._last_wake_time) < self.cooldown_seconds
        ):
            return False
        if detector.detect(samples_16k, sensitivity=self.sensitivity):
            self._last_wake_time = monotonic_time
            return True
        return False
