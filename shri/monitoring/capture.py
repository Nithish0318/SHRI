"""Screen capture contracts and capacity-1 stale-replacing frame queue."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Protocol

from shri.monitoring.scope import CaptureRegion, ForegroundSnapshot


@dataclass(frozen=True, slots=True, repr=False)
class CapturedFrame:
    """In-memory captured frame tagged with scope generation (never logged)."""

    generation: int
    width: int
    height: int
    grayscale_bytes: bytes
    raw_image_bytes: bytes
    monotonic_time: float


class ScreenCapturer(Protocol):
    """Capture contract implemented by WGC, MSS (visible region), or test fixtures."""

    def capture_window(
        self,
        snapshot: ForegroundSnapshot,
        *,
        generation: int,
        region: CaptureRegion | None = None,
    ) -> CapturedFrame | None: ...


class SingleFrameQueue:
    """Capacity-1 queue that replaces stale frames and clears on stop."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._latest: CapturedFrame | None = None

    def put(self, frame: CapturedFrame) -> None:
        with self._lock:
            self._latest = frame

    def pop(self) -> CapturedFrame | None:
        with self._lock:
            frame = self._latest
            self._latest = None
            return frame

    def clear(self) -> None:
        with self._lock:
            self._latest = None
