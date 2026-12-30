"""Coordinated screen monitoring session (Off, Basic, Smart, Intelligent)."""

from __future__ import annotations

from dataclasses import dataclass

from shri.core.ports import TextReader
from shri.monitoring.capture import CapturedFrame, ScreenCapturer, SingleFrameQueue
from shri.monitoring.changes import ChangeDetector
from shri.monitoring.ephemeral_buffer import EphemeralScreenBuffer
from shri.monitoring.guard import ScopeGuard
from shri.monitoring.rules import ErrorOccurrenceTracker, ProactiveSuggestion
from shri.monitoring.scope import ForegroundSnapshot, MonitoringMode, MonitoringScope
from shri.security.redaction import redact_sensitive_text


@dataclass(frozen=True, slots=True)
class TickOutcome:
    """Result of a single monitoring tick."""

    mode: MonitoringMode
    allowed: bool
    reason: str
    ran_capture: bool = False
    ran_ocr: bool = False
    ocr_language: str | None = None
    next_interval_seconds: float = 2.0
    suggestion: ProactiveSuggestion | None = None


class MonitoringSession:
    """Runs Off/Basic/Smart/Intelligent monitoring ticks with strict scope enforcement."""

    def __init__(
        self,
        *,
        guard: ScopeGuard,
        capturer: ScreenCapturer,
        text_reader: TextReader,
        change_detector: ChangeDetector | None = None,
        buffer: EphemeralScreenBuffer | None = None,
        rules: ErrorOccurrenceTracker | None = None,
    ) -> None:
        self._guard = guard
        self._capturer = capturer
        self._text_reader = text_reader
        self._changes = change_detector or ChangeDetector()
        self._buffer = buffer or EphemeralScreenBuffer()
        self._rules = rules or ErrorOccurrenceTracker()
        self._frame_queue = SingleFrameQueue()
        self._focused_seconds: float = 0.0
        self._last_tick_time: float | None = None

    @property
    def focused_seconds(self) -> float:
        return self._focused_seconds

    @property
    def buffer(self) -> EphemeralScreenBuffer:
        return self._buffer

    def start(self, mode: MonitoringMode, scope: MonitoringScope) -> int:
        self._focused_seconds = 0.0
        self._last_tick_time = None
        self._changes.reset()
        self._frame_queue.clear()
        self._buffer.clear()
        self._rules.clear()
        return self._guard.start(mode, scope)

    def stop(self, reason: str = "stopped") -> int:
        gen = self._guard.stop(reason)
        self._frame_queue.clear()
        self._buffer.clear()
        self._rules.clear()
        self._changes.reset()
        self._last_tick_time = None
        return gen

    def pause(self, reason: str = "user_paused", *, require_reselection: bool = False) -> int:
        gen = self._guard.pause(reason, require_reselection=require_reselection)
        self._frame_queue.clear()
        self._buffer.clear()
        return gen

    async def tick(
        self,
        snapshot: ForegroundSnapshot,
        monotonic_time: float,
    ) -> TickOutcome:
        """Execute one bounded monitoring sample."""
        mode = self._guard.mode
        if mode == MonitoringMode.OFF:
            return TickOutcome(mode=mode, allowed=False, reason="monitoring_off")

        ok, reason = self._guard.validate_snapshot(snapshot)
        if not ok:
            self._frame_queue.clear()
            self._buffer.clear()
            self._last_tick_time = None
            return TickOutcome(mode=mode, allowed=False, reason=reason)

        if self._last_tick_time is not None and monotonic_time > self._last_tick_time:
            self._focused_seconds += monotonic_time - self._last_tick_time
        self._last_tick_time = monotonic_time

        # Basic mode tracks only approved app focus duration; zero frame reads or OCR.
        if mode == MonitoringMode.BASIC:
            return TickOutcome(
                mode=mode,
                allowed=True,
                reason="basic_focus_tracked",
                ran_capture=False,
                ran_ocr=False,
            )

        gen_before = self._guard.generation
        scope = self._guard.scope
        region = scope.region if scope is not None else None
        frame: CapturedFrame | None = self._capturer.capture_window(
            snapshot, generation=gen_before, region=region
        )
        if frame is None:
            return TickOutcome(mode=mode, allowed=True, reason="capture_skipped", ran_capture=False)

        # Re-check generation after capture (never use stale frame).
        if frame.generation != self._guard.generation:
            return TickOutcome(
                mode=mode,
                allowed=False,
                reason="stale_frame_discarded",
                ran_capture=True,
            )

        self._frame_queue.put(frame)
        queued = self._frame_queue.pop()
        if queued is None or queued.generation != self._guard.generation:
            return TickOutcome(mode=mode, allowed=False, reason="stale_frame_discarded")

        decision = self._changes.evaluate(queued.grayscale_bytes, monotonic_time)
        if not decision.should_run_ocr:
            return TickOutcome(
                mode=mode,
                allowed=True,
                reason=decision.reason,
                ran_capture=True,
                ran_ocr=False,
                next_interval_seconds=decision.next_interval_seconds,
            )

        ocr_result = await self._text_reader.read(queued.raw_image_bytes)

        # Discard OCR result if scope or generation changed while OCR was running.
        if queued.generation != self._guard.generation or self._guard.paused_reason is not None:
            self._buffer.clear()
            return TickOutcome(
                mode=mode,
                allowed=False,
                reason="ocr_discarded_scope_changed",
                ran_capture=True,
                ran_ocr=True,
            )

        if ocr_result.language == "unsupported":
            return TickOutcome(
                mode=mode,
                allowed=True,
                reason="unsupported_ocr_language",
                ran_capture=True,
                ran_ocr=True,
                ocr_language="unsupported",
                next_interval_seconds=decision.next_interval_seconds,
            )

        sanitized = redact_sensitive_text(ocr_result.text)
        self._buffer.put(
            generation=queued.generation,
            app_alias=snapshot.app_alias,
            sanitized_text=sanitized,
            monotonic_time=monotonic_time,
        )
        suggestion = self._rules.observe_text(sanitized, monotonic_time)
        return TickOutcome(
            mode=mode,
            allowed=True,
            reason="ocr_processed",
            ran_capture=True,
            ran_ocr=True,
            ocr_language=ocr_result.language,
            next_interval_seconds=decision.next_interval_seconds,
            suggestion=suggestion,
        )
