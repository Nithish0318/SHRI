"""Local Windows speech synthesis and interruptible playback queue."""

from __future__ import annotations

import threading
from collections import deque
from collections.abc import Callable
from typing import Protocol


class LocalTtsEngine(Protocol):
    """Local-only speech synthesis contract (never sends text to remote TTS)."""

    def list_voices(self) -> list[str]: ...
    def speak(self, text: str, *, language: str = "English") -> bool: ...
    def stop(self) -> None: ...


class SpeechOutputQueue:
    """Manages local TTS output and clears immediately on interruption."""

    def __init__(self, engine: LocalTtsEngine | None = None) -> None:
        self._engine = engine
        self._lock = threading.Lock()
        self._pending: deque[str] = deque()
        self._speaking = False

    @property
    def engine(self) -> LocalTtsEngine | None:
        return self._engine

    def set_engine(self, engine: LocalTtsEngine) -> None:
        """Swap the underlying modular TTS engine safely."""
        self.interrupt()
        with self._lock:
            self._engine = engine

    @property
    def is_speaking(self) -> bool:
        with self._lock:
            return self._speaking

    def configure(
        self,
        *,
        voice_name: str | None = None,
        speed: float | None = None,
        volume: float | None = None,
        pitch: int | None = None,
        female_only: bool | None = None,
        output_device: int | str | None = None,
        on_output_level: Callable[[float], None] | None = None,
    ) -> None:
        if self._engine is None:
            return
        cfg = getattr(self._engine, "configure", None)
        if callable(cfg):
            cfg(
                voice_name=voice_name,
                speed=speed,
                volume=volume,
                pitch=pitch,
                female_only=female_only,
                output_device=output_device,
                on_output_level=on_output_level,
            )

    def list_voices(self) -> list[str]:
        if self._engine is None:
            return []
        return self._engine.list_voices()

    def enqueue(self, text: str, *, language: str = "English") -> bool:
        if not text.strip():
            return False
        with self._lock:
            self._pending.append(text)
            if self._engine is None:
                return False
            self._speaking = True
            item = self._pending.popleft()
        try:
            return self._engine.speak(item, language=language)
        finally:
            with self._lock:
                self._speaking = False

    def interrupt(self) -> int:
        """Stop current playback and drop all queued utterances."""
        with self._lock:
            dropped = len(self._pending)
            self._pending.clear()
            self._speaking = False
        if self._engine is not None:
            self._engine.stop()
        return dropped
