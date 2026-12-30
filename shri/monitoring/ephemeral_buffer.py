"""Ephemeral in-memory screen context and fingerprint buffer."""

from __future__ import annotations

import threading
from dataclasses import dataclass


@dataclass(frozen=True, slots=True, repr=False)
class SanitizedContextEntry:
    """Short-lived sanitized OCR excerpt (never persisted)."""

    generation: int
    app_alias: str
    sanitized_text: str
    expires_at_monotonic: float


class EphemeralScreenBuffer:
    """Holds sanitized context for <=60s and clears immediately on stop/scope loss."""

    CONTEXT_TTL_SECONDS = 60.0

    def __init__(self, context_ttl_seconds: float = CONTEXT_TTL_SECONDS) -> None:
        self._ttl = context_ttl_seconds
        self._lock = threading.Lock()
        self._latest: SanitizedContextEntry | None = None

    def put(
        self,
        *,
        generation: int,
        app_alias: str,
        sanitized_text: str,
        monotonic_time: float,
    ) -> None:
        with self._lock:
            self._latest = SanitizedContextEntry(
                generation=generation,
                app_alias=app_alias,
                sanitized_text=sanitized_text,
                expires_at_monotonic=monotonic_time + self._ttl,
            )

    def get_latest(self, *, generation: int, monotonic_time: float) -> SanitizedContextEntry | None:
        with self._lock:
            entry = self._latest
            if entry is None:
                return None
            if entry.generation != generation or monotonic_time >= entry.expires_at_monotonic:
                self._latest = None
                return None
            return entry

    def clear(self) -> None:
        with self._lock:
            self._latest = None
