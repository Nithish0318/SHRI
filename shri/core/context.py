"""Short-lived desktop and conversation target context with staleness invalidation."""

from __future__ import annotations

import time
from dataclasses import dataclass, field


@dataclass(slots=True)
class ShortLivedContext:
    """Tracks the most recent verified app, window, tab, and search results."""

    last_app: str | None = None
    last_window: str | None = None
    last_tab: str | None = None
    last_results: list[dict[str, str]] = field(default_factory=list)
    last_result_index: int = -1
    last_foreground_hwnd: int | None = None
    updated_at: float = field(default_factory=time.monotonic)
    ttl_seconds: float = 300.0

    def is_expired(self, now: float | None = None) -> bool:
        current = time.monotonic() if now is None else now
        return (current - self.updated_at) > self.ttl_seconds

    def invalidate_if_window_changed(self, current_hwnd: int | None) -> bool:
        """Invalidate window-bound targets if the user switched foreground windows."""
        if (
            self.last_foreground_hwnd is not None
            and current_hwnd is not None
            and current_hwnd != self.last_foreground_hwnd
        ):
            self.last_window = None
            self.last_app = None
            self.last_foreground_hwnd = current_hwnd
            return True
        return False

    def record_app(
        self, app_name: str, window_title: str | None = None, hwnd: int | None = None
    ) -> None:
        self.last_app = app_name
        self.last_window = window_title or app_name
        if hwnd is not None:
            self.last_foreground_hwnd = hwnd
        self.updated_at = time.monotonic()

    def record_window(self, window_title: str, hwnd: int | None = None) -> None:
        self.last_window = window_title
        if hwnd is not None:
            self.last_foreground_hwnd = hwnd
        self.updated_at = time.monotonic()

    def record_tab(self, tab_title_or_url: str) -> None:
        self.last_tab = tab_title_or_url
        self.updated_at = time.monotonic()

    def record_results(self, results: list[dict[str, str]]) -> None:
        self.last_results = list(results)
        self.last_result_index = 0 if results else -1
        self.updated_at = time.monotonic()

    def resolve_window_target(self, current_hwnd: int | None = None) -> str | None:
        if self.is_expired():
            self.clear()
            return None
        self.invalidate_if_window_changed(current_hwnd)
        return self.last_window or self.last_app

    def next_result(self) -> dict[str, str] | None:
        if not self.last_results:
            return None
        nxt = self.last_result_index + 1
        if 0 <= nxt < len(self.last_results):
            self.last_result_index = nxt
            return self.last_results[nxt]
        return None

    def clear(self) -> None:
        self.last_app = None
        self.last_window = None
        self.last_tab = None
        self.last_results.clear()
        self.last_result_index = -1
        self.last_foreground_hwnd = None
