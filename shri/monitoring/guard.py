"""Scope guard managing consent, generation counter, pause, and expiry."""

from __future__ import annotations

import threading
from datetime import datetime, timedelta

from shri.core.ports import Clock, SystemClock
from shri.monitoring.scope import (
    ForegroundSnapshot,
    MonitoringMode,
    MonitoringScope,
    is_sensitive_target,
)


class ScopeGuard:
    """Owns monitoring authorization, generation counter, and fail-closed checks."""

    DEFAULT_SESSION_MINUTES = 15

    def __init__(
        self,
        clock: Clock | None = None,
        session_minutes: int = DEFAULT_SESSION_MINUTES,
    ) -> None:
        self._clock = clock or SystemClock()
        self._session_minutes = session_minutes
        self._lock = threading.RLock()
        self._mode = MonitoringMode.OFF
        self._scope: MonitoringScope | None = None
        self._expires_at: datetime | None = None
        self._generation = 0
        self._paused_reason: str | None = None
        self._requires_reselection = False

    @property
    def mode(self) -> MonitoringMode:
        with self._lock:
            return self._mode

    @property
    def generation(self) -> int:
        with self._lock:
            return self._generation

    @property
    def paused_reason(self) -> str | None:
        with self._lock:
            return self._paused_reason

    @property
    def scope(self) -> MonitoringScope | None:
        with self._lock:
            return self._scope

    @property
    def requires_reselection(self) -> bool:
        with self._lock:
            return self._requires_reselection

    def start(self, mode: MonitoringMode, scope: MonitoringScope) -> int:
        """Start monitoring for an explicit approved scope and return new generation."""
        if mode == MonitoringMode.OFF:
            return self.stop("mode_off")
        now = self._clock.now()
        with self._lock:
            self._generation += 1
            self._mode = mode
            self._scope = scope
            self._expires_at = now + timedelta(minutes=self._session_minutes)
            self._paused_reason = None
            self._requires_reselection = False
            return self._generation

    def extend_session(self, extra_minutes: int | None = None) -> datetime | None:
        """Explicitly extend an active monitoring session."""
        with self._lock:
            if self._mode == MonitoringMode.OFF or self._scope is None:
                return None
            mins = extra_minutes or self._session_minutes
            self._expires_at = self._clock.now() + timedelta(minutes=mins)
            return self._expires_at

    def pause(self, reason: str, *, require_reselection: bool = False) -> int:
        """Pause monitoring, increment generation, and optionally require reselection."""
        with self._lock:
            self._generation += 1
            self._paused_reason = reason
            if require_reselection:
                self._requires_reselection = True
                self._scope = None
            return self._generation

    def stop(self, reason: str = "stopped") -> int:
        """Stop monitoring completely, clear scope, and increment generation."""
        with self._lock:
            self._generation += 1
            self._mode = MonitoringMode.OFF
            self._scope = None
            self._expires_at = None
            self._paused_reason = reason
            self._requires_reselection = True
            return self._generation

    def validate_snapshot(self, snapshot: ForegroundSnapshot) -> tuple[bool, str]:
        """Verify that the current foreground state matches the approved scope."""
        with self._lock:
            if self._mode == MonitoringMode.OFF:
                return False, "monitoring_off"
            if self._paused_reason is not None:
                return False, f"paused:{self._paused_reason}"
            if self._requires_reselection or self._scope is None:
                return False, "reselection_required"
            if self._expires_at is not None and self._clock.now() >= self._expires_at:
                self.pause("session_expired", require_reselection=True)
                return False, "session_expired"

            if snapshot.is_system_locked:
                self.pause("system_locked", require_reselection=True)
                return False, "system_locked"
            if snapshot.is_sleeping:
                self.pause("system_sleeping", require_reselection=True)
                return False, "system_sleeping"
            if snapshot.is_secure_desktop:
                self.pause("secure_desktop", require_reselection=True)
                return False, "secure_desktop"
            if not snapshot.target_exists:
                self.pause("target_destroyed", require_reselection=True)
                return False, "target_destroyed"

            sensitive, reason = is_sensitive_target(snapshot)
            if sensitive:
                self.pause(reason, require_reselection=False)
                return False, reason

            if snapshot.is_minimized:
                return False, "window_minimized"
            if snapshot.is_obscured:
                return False, "region_obscured"

            scope = self._scope
            if (
                snapshot.hwnd != scope.hwnd
                or snapshot.process_id != scope.process_id
                or snapshot.process_start_time != scope.process_start_time
            ):
                self.pause("foreground_switched", require_reselection=False)
                return False, "foreground_switched"

            return True, "ok"
