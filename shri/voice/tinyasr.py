"""TinyASR speech recognition contract (partial vs committed vs end-of-turn)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol


class TranscriptKind(StrEnum):
    PARTIAL = "partial"
    COMMITTED = "committed"
    END_OF_TURN = "end_of_turn"


@dataclass(frozen=True, slots=True)
class TranscriptEvent:
    """Speech recognition output; only COMMITTED/END_OF_TURN may trigger requests."""

    kind: TranscriptKind
    text: str
    language: str
    latency_ms: float = 0.0

    @property
    def is_executable(self) -> bool:
        return self.kind in (TranscriptKind.COMMITTED, TranscriptKind.END_OF_TURN)


class SpeechRecognizer(Protocol):
    """Contract for TinyASR or compatible local ASR engines."""

    def accept_audio(self, float_samples_16k: list[float]) -> list[TranscriptEvent]: ...
    def reset(self) -> None: ...
