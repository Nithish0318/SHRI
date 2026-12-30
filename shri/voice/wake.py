"""Optional local wake word & VAD contract with cooldown, mute enforcement, and openWakeWord."""

from __future__ import annotations

import importlib.util
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol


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


class OpenWakeWordDetector:
    """Local openWakeWord adapter supporting built-in models (e.g. hey_jarvis) or custom .onnx."""

    def __init__(self, model_name_or_path: str = "hey_jarvis") -> None:
        self._model_spec = model_name_or_path.strip() or "hey_jarvis"
        self._model: Any = None
        self._load_error: str | None = None
        self._model_key: str | None = None

    @property
    def model_spec(self) -> str:
        return self._model_spec

    @property
    def load_error(self) -> str | None:
        return self._load_error

    def is_available(self) -> tuple[bool, str]:
        if importlib.util.find_spec("openwakeword") is None:
            return False, "openwakeword package is not installed (run scripts/setup_voice.ps1)."
        if self._model_spec.lower() in ("hey_shri", "hey shri", "shri"):
            return (
                False,
                "Custom 'Hey Shri' wake-word model is not installed; "
                "using manual mic activation or select 'hey_jarvis'.",
            )
        if self._model_spec.endswith((".onnx", ".tflite")) and not Path(self._model_spec).exists():
            return False, f"Custom wake-word model file not found: {self._model_spec}"
        return True, "ready"

    def set_model(self, model_name_or_path: str) -> None:
        cleaned = model_name_or_path.strip() or "hey_jarvis"
        if cleaned != self._model_spec:
            self._model_spec = cleaned
            self._model = None
            self._load_error = None
            self._model_key = None

    def _ensure_loaded(self) -> bool:
        if self._model is not None:
            return True
        ok, reason = self.is_available()
        if not ok:
            self._load_error = reason
            return False
        try:
            from openwakeword.model import Model  # type: ignore[import-untyped]

            self._model = Model(
                wakeword_models=[self._model_spec],
                inference_framework="onnx",
            )
            keys = list(self._model.models.keys())
            self._model_key = keys[0] if keys else None
            self._load_error = None
            return True
        except Exception as exc:
            self._model = None
            self._load_error = f"openWakeWord load failed: {exc}"
            return False

    def reset(self) -> None:
        if self._model is not None:
            try:
                self._model.reset()
            except Exception:
                pass

    def detect(self, float_samples_16k: list[float], *, sensitivity: float) -> bool:
        if not float_samples_16k or not self._ensure_loaded():
            return False
        try:
            import numpy as np

            pcm16 = (np.clip(np.asarray(float_samples_16k, dtype=np.float32), -1.0, 1.0) * 32767.0).astype(
                np.int16
            )
            scores = self._model.predict(pcm16)
            if not isinstance(scores, dict) or not scores:
                return False
            score = (
                float(scores.get(self._model_key, 0.0))
                if self._model_key
                else max(float(v) for v in scores.values())
            )
            return score >= float(sensitivity)
        except Exception:
            return False
