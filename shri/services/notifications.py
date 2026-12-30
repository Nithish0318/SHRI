"""Privacy-safe local notifications (never displays private screen excerpts)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class NotificationItem:
    title: str
    body: str


class NotificationService:
    """Buffers or dispatches non-sensitive local notifications."""

    def __init__(self) -> None:
        self._history: list[NotificationItem] = []

    def notify(self, title: str, safe_body: str) -> NotificationItem:
        item = NotificationItem(title=title[:80], body=safe_body[:160])
        self._history.append(item)
        return item

    def recent(self) -> list[NotificationItem]:
        return list(self._history[-20:])
