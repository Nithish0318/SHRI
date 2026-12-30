"""Low-resource pixel change detection, OCR rate-limiting, and static backoff."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ChangeDecision:
    """Outcome of evaluating a new frame against the previous sample."""

    should_run_ocr: bool
    changed_ratio: float
    next_interval_seconds: float
    reason: str


class ChangeDetector:
    """Detects meaningful visual changes while backing off on static scenes."""

    def __init__(
        self,
        *,
        pixel_threshold: int = 20,
        min_changed_ratio: float = 0.03,
        debounce_seconds: float = 0.75,
        ocr_cooldown_seconds: float = 5.0,
        base_interval_seconds: float = 2.0,
        static_backoff_seconds: float = 10.0,
    ) -> None:
        self._pixel_threshold = pixel_threshold
        self._min_changed_ratio = min_changed_ratio
        self._debounce_seconds = debounce_seconds
        self._ocr_cooldown_seconds = ocr_cooldown_seconds
        self._base_interval_seconds = base_interval_seconds
        self._static_backoff_seconds = static_backoff_seconds

        self._prev_gray: bytes | None = None
        self._last_ocr_time: float | None = None
        self._last_change_time: float | None = None
        self._static_streak: int = 0

    def reset(self) -> None:
        self._prev_gray = None
        self._last_ocr_time = None
        self._last_change_time = None
        self._static_streak = 0

    def evaluate(self, grayscale_bytes: bytes, monotonic_time: float) -> ChangeDecision:
        """Compare grayscale bytes against previous frame and enforce rate limits."""
        if self._prev_gray is None or len(self._prev_gray) != len(grayscale_bytes):
            self._prev_gray = grayscale_bytes
            self._last_ocr_time = monotonic_time
            self._static_streak = 0
            return ChangeDecision(
                should_run_ocr=True,
                changed_ratio=1.0,
                next_interval_seconds=self._base_interval_seconds,
                reason="first_frame",
            )

        total = len(grayscale_bytes)
        if total == 0:
            return ChangeDecision(
                should_run_ocr=False,
                changed_ratio=0.0,
                next_interval_seconds=self._static_backoff_seconds,
                reason="empty_frame",
            )

        changed = sum(
            1
            for a, b in zip(self._prev_gray, grayscale_bytes, strict=True)
            if abs(a - b) >= self._pixel_threshold
        )
        ratio = changed / total
        self._prev_gray = grayscale_bytes

        if ratio < self._min_changed_ratio:
            self._static_streak += 1
            interval = (
                self._static_backoff_seconds
                if self._static_streak >= 2
                else self._base_interval_seconds
            )
            return ChangeDecision(
                should_run_ocr=False,
                changed_ratio=ratio,
                next_interval_seconds=interval,
                reason="static_backoff" if self._static_streak >= 2 else "below_threshold",
            )

        self._static_streak = 0
        if (
            self._last_change_time is not None
            and (monotonic_time - self._last_change_time) < self._debounce_seconds
        ):
            self._last_change_time = monotonic_time
            return ChangeDecision(
                should_run_ocr=False,
                changed_ratio=ratio,
                next_interval_seconds=self._base_interval_seconds,
                reason="debounced",
            )

        self._last_change_time = monotonic_time
        if (
            self._last_ocr_time is not None
            and (monotonic_time - self._last_ocr_time) < self._ocr_cooldown_seconds
        ):
            return ChangeDecision(
                should_run_ocr=False,
                changed_ratio=ratio,
                next_interval_seconds=self._base_interval_seconds,
                reason="ocr_rate_limited",
            )

        self._last_ocr_time = monotonic_time
        return ChangeDecision(
            should_run_ocr=True,
            changed_ratio=ratio,
            next_interval_seconds=self._base_interval_seconds,
            reason="significant_change",
        )
