"""Voice activity detection, RMS metering, and silence endpointing."""

from __future__ import annotations

import math
from dataclasses import dataclass


def compute_rms(samples: list[float]) -> float:
    """Return normalized RMS amplitude in [0.0, 1.0] for mono float samples."""
    if not samples:
        return 0.0
    total = 0.0
    for s in samples:
        total += s * s
    rms = math.sqrt(total / len(samples))
    # Scale speech RMS (~0.01 - 0.35) into a responsive [0, 1] meter range.
    return max(0.0, min(1.0, rms * 4.5))


@dataclass(slots=True)
class VadFrameResult:
    """Result of feeding a frame of 16 kHz audio to SilenceEndpointDetector."""

    rms: float
    is_speech: bool
    speech_started: bool
    end_of_turn: bool
    in_utterance: bool


class SilenceEndpointDetector:
    """Energy-based VAD + trailing-silence endpointing on 16 kHz mono float audio."""

    SAMPLE_RATE_HZ = 16000

    def __init__(
        self,
        *,
        sensitivity: float = 0.5,
        silence_ms: int = 750,
        min_speech_ms: int = 200,
        max_utterance_ms: int = 20000,
    ) -> None:
        self._sensitivity = max(0.05, min(1.0, float(sensitivity)))
        self._silence_samples_limit = int(self.SAMPLE_RATE_HZ * (silence_ms / 1000.0))
        self._min_speech_samples = int(self.SAMPLE_RATE_HZ * (min_speech_ms / 1000.0))
        self._max_utterance_samples = int(self.SAMPLE_RATE_HZ * (max_utterance_ms / 1000.0))
        self._in_utterance = False
        self._speech_samples = 0
        self._silence_samples = 0
        self._total_samples = 0

    @property
    def sensitivity(self) -> float:
        return self._sensitivity

    def set_sensitivity(self, sensitivity: float) -> None:
        self._sensitivity = max(0.05, min(1.0, float(sensitivity)))

    @property
    def threshold(self) -> float:
        # Higher sensitivity -> lower RMS threshold.
        # sensitivity=1.0 -> 0.012, sensitivity=0.5 -> 0.032, sensitivity=0.05 -> 0.10
        return max(0.008, 0.105 - (self._sensitivity * 0.093))

    def reset(self) -> None:
        self._in_utterance = False
        self._speech_samples = 0
        self._silence_samples = 0
        self._total_samples = 0

    def process(self, samples_16k: list[float]) -> VadFrameResult:
        if not samples_16k:
            return VadFrameResult(
                rms=0.0,
                is_speech=False,
                speech_started=False,
                end_of_turn=False,
                in_utterance=self._in_utterance,
            )

        rms = compute_rms(samples_16k)
        is_speech = rms >= self.threshold
        speech_started = False
        end_of_turn = False
        n = len(samples_16k)

        if is_speech:
            if not self._in_utterance:
                self._in_utterance = True
                self._speech_samples = 0
                self._silence_samples = 0
                self._total_samples = 0
                speech_started = True
            self._speech_samples += n
            self._silence_samples = 0
            self._total_samples += n
        elif self._in_utterance:
            self._silence_samples += n
            self._total_samples += n
            if (
                self._silence_samples >= self._silence_samples_limit
                or self._total_samples >= self._max_utterance_samples
            ):
                if self._speech_samples >= self._min_speech_samples:
                    end_of_turn = True
                self.reset()

        if self._total_samples >= self._max_utterance_samples:
            end_of_turn = self._speech_samples >= self._min_speech_samples
            self.reset()
        return VadFrameResult(
            rms=rms,
            is_speech=is_speech,
            speech_started=speech_started,
            end_of_turn=end_of_turn,
            in_utterance=self._in_utterance,
        )
