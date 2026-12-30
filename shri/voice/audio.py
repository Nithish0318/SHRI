"""Audio format conversion and bounded capture queues."""

from __future__ import annotations

import array
import threading
from collections import deque
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class AudioChunk:
    """Mono PCM16 audio chunk with sample rate."""

    pcm16_bytes: bytes
    sample_rate_hz: int = 16000


def pcm16_to_float32_mono(pcm16_bytes: bytes) -> list[float]:
    """Convert little-endian signed 16-bit PCM bytes to normalized [-1.0, 1.0] floats."""
    if not pcm16_bytes:
        return []
    samples = array.array("h")
    usable = len(pcm16_bytes) - (len(pcm16_bytes) % 2)
    samples.frombytes(pcm16_bytes[:usable])
    return [s / 32768.0 for s in samples]


class BoundedAudioQueue:
    """Thread-safe bounded audio queue that drops oldest chunks when full."""

    def __init__(self, max_chunks: int = 32) -> None:
        self._queue: deque[AudioChunk] = deque(maxlen=max_chunks)
        self._lock = threading.Lock()

    def push(self, chunk: AudioChunk) -> None:
        with self._lock:
            self._queue.append(chunk)

    def pop_all(self) -> list[AudioChunk]:
        with self._lock:
            items = list(self._queue)
            self._queue.clear()
            return items

    def clear(self) -> None:
        with self._lock:
            self._queue.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._queue)
