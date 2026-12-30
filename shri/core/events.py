"""In-process typed event bus for SHRI."""

from __future__ import annotations

import threading
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime

from shri.core.state import AssistantState, PermissionState


@dataclass(frozen=True, slots=True)
class DomainEvent:
    """Base event published on the internal event bus."""

    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))


@dataclass(frozen=True, slots=True)
class StateChangedEvent(DomainEvent):
    previous: AssistantState = AssistantState.STARTING
    current: AssistantState = AssistantState.IDLE


@dataclass(frozen=True, slots=True)
class PermissionChangedEvent(DomainEvent):
    permissions: PermissionState = field(default_factory=PermissionState)


@dataclass(frozen=True, slots=True)
class ReplyEvent(DomainEvent):
    request_id: str = ""
    text: str = ""
    is_final: bool = True


@dataclass(frozen=True, slots=True)
class StopAllEvent(DomainEvent):
    reason: str = "user_requested"


EventHandler = Callable[[DomainEvent], None]


class EventBus:
    """Thread-safe synchronous publish/subscribe event bus."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._subscribers: dict[type[DomainEvent], list[EventHandler]] = defaultdict(list)

    def subscribe(self, event_type: type[DomainEvent], handler: EventHandler) -> Callable[[], None]:
        """Register a handler for an event type and return an unsubscribe function."""
        with self._lock:
            self._subscribers[event_type].append(handler)

        def unsubscribe() -> None:
            with self._lock:
                handlers = self._subscribers.get(event_type)
                if handlers and handler in handlers:
                    handlers.remove(handler)

        return unsubscribe

    def publish(self, event: DomainEvent) -> None:
        """Deliver an event to all subscribers of its exact type or base DomainEvent."""
        with self._lock:
            handlers = list(self._subscribers.get(type(event), []))
            if type(event) is not DomainEvent:
                handlers.extend(self._subscribers.get(DomainEvent, []))
        for handler in handlers:
            handler(event)
