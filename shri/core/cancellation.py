"""Thread-safe cooperative cancellation token."""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from concurrent.futures import CancelledError
from contextlib import contextmanager
from contextvars import ContextVar


class CancellationToken:
    """Cooperative cancellation signal shared across async and worker boundaries."""

    def __init__(self) -> None:
        self._event = threading.Event()
        self._lock = threading.Lock()
        self._callbacks: list[Callable[[], None]] = []

    @property
    def is_cancelled(self) -> bool:
        return self._event.is_set()

    def cancel(self) -> None:
        """Mark cancelled and invoke registered callbacks once."""
        with self._lock:
            if self._event.is_set():
                return
            self._event.set()
            callbacks = list(self._callbacks)
            self._callbacks.clear()
        for cb in callbacks:
            try:
                cb()
            except Exception:
                # Cancellation callbacks must not prevent other cleanup handlers from running.
                continue

    def on_cancel(self, callback: Callable[[], None]) -> None:
        """Register a callback to run when cancelled (or immediately if already cancelled)."""
        run_now = False
        with self._lock:
            if self._event.is_set():
                run_now = True
            else:
                self._callbacks.append(callback)
        if run_now:
            callback()

_stop: ContextVar[Callable[[],bool]] = ContextVar("tool_stop",default=lambda:False)

@contextmanager
def guard(stop:Callable[[],bool])->Iterator[None]:
    token=_stop.set(stop)
    try:
        yield
    finally:
        _stop.reset(token)

def checkpoint()->None:
    if _stop.get()():
        raise CancelledError
