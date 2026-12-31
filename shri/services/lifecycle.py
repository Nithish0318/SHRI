"""Assistant state machine and emergency Stop All controller."""

from __future__ import annotations

import threading

from shri.core.cancellation import CancellationToken
from shri.core.events import (
    EventBus,
    PermissionChangedEvent,
    StateChangedEvent,
    StopAllEvent,
)
from shri.core.state import AssistantState, PermissionState
from shri.security.approvals import ApprovalBroker
from shri.security.permission_manager import PermissionManager


class AssistantController:
    """Owns assistant state transitions, permission toggles, and Stop All."""

    def __init__(
        self,
        event_bus: EventBus,
        broker: ApprovalBroker,
        permission_manager: PermissionManager | None = None,
    ) -> None:
        from shri.security.access import Access
        self.access=Access()
        self._bus = event_bus
        self._broker = broker
        self._permission_manager = permission_manager
        self._lock = threading.RLock()
        self._state = AssistantState.IDLE
        self._permissions = PermissionState(
            microphone_muted=True,
            monitoring_mode="off",
            cloud_enabled=False,
        )
        self._active_tokens: list[CancellationToken] = []

    @property
    def state(self) -> AssistantState:
        with self._lock:
            return self._state

    @property
    def permissions(self) -> PermissionState:
        with self._lock:
            return self._permissions

    def set_state(self, new_state: AssistantState) -> None:
        with self._lock:
            if new_state == self._state:
                return
            prev = self._state
            self._state = new_state
        self._bus.publish(StateChangedEvent(previous=prev, current=new_state))



    def update_permissions(
        self,
        *,
        microphone_muted: bool | None = None,
        monitoring_mode: str | None = None,
        cloud_enabled: bool | None = None,
    ) -> PermissionState:
        if monitoring_mode and monitoring_mode!="off" and not self.access.has("screen"):
            raise ValueError("Enable screen observation in Settings")
        if microphone_muted is False and not self.access.has("mic"):
            raise ValueError("Enable microphone access in Settings")
        with self._lock:
            updated = PermissionState(
                microphone_muted=(
                    self._permissions.microphone_muted
                    if microphone_muted is None
                    else microphone_muted
                ),
                monitoring_mode=(
                    self._permissions.monitoring_mode
                    if monitoring_mode is None
                    else monitoring_mode
                ),
                cloud_enabled=(
                    self._permissions.cloud_enabled if cloud_enabled is None else cloud_enabled
                ),
            )
            self._permissions = updated
        self._bus.publish(PermissionChangedEvent(permissions=updated))
        return updated

    def new_request_token(self) -> CancellationToken:
        token = CancellationToken()
        with self._lock:
            # Prune already-cancelled tokens so list stays bounded.
            self._active_tokens = [t for t in self._active_tokens if not t.is_cancelled]
            self._active_tokens.append(token)
        return token

    def finish_request(self, token: CancellationToken) -> None:
        """Drop completed requests from long-lived hands-free sessions."""
        with self._lock:
            if token in self._active_tokens:
                self._active_tokens.remove(token)

    def stop_all(self, reason: str = "user_stop_all") -> int:
        """Invalidate approvals, cancel active tasks, mute mic, and turn monitoring off."""
        with self._lock:
            tokens = list(self._active_tokens)
            self._active_tokens.clear()
            prev = self._state
            self._state = AssistantState.IDLE
            self._permissions = PermissionState(
                microphone_muted=True,
                monitoring_mode="off",
                cloud_enabled=False,
            )
            perms = self._permissions

        for token in tokens:
            token.cancel()

        invalidated = self._broker.invalidate_all()
        if self._permission_manager is not None:
            self._permission_manager.clear_session_approvals()
        self._bus.publish(PermissionChangedEvent(permissions=perms))
        if prev != AssistantState.IDLE:
            self._bus.publish(StateChangedEvent(previous=prev, current=AssistantState.IDLE))
        self._bus.publish(StopAllEvent(reason=reason))
        return invalidated
