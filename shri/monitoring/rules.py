"""Pure proactive error rules with occurrence tracking and 15-minute cooldown."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

from shri.security.redaction import redact_sensitive_text

_ERROR_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("ModuleNotFoundError", re.compile(r"ModuleNotFoundError:\s*[^\r\n]+")),
    ("SyntaxError", re.compile(r"SyntaxError:\s*[^\r\n]+")),
    ("Traceback", re.compile(r"Traceback \(most recent call last\):")),
)


@dataclass(frozen=True, slots=True, repr=False)
class ProactiveSuggestion:
    """Local suggestion emitted when an error repeats across separate runs."""

    fingerprint: str
    error_kind: str
    sanitized_excerpt: str
    prompt_text: str


class ErrorOccurrenceTracker:
    """Tracks distinct error appearances (disappear + return) with 15-minute cooldown."""

    OCCURRENCE_WINDOW_SECONDS = 600.0  # 10 minutes
    COOLDOWN_SECONDS = 900.0  # 15 minutes
    TRIGGER_COUNT = 3

    def __init__(self) -> None:
        self._disabled = False
        self._active_fingerprints: set[str] = set()
        self._timestamps: dict[str, list[float]] = {}
        self._cooldown_until: dict[str, float] = {}

    @property
    def disabled(self) -> bool:
        return self._disabled

    def disable(self) -> None:
        self._disabled = True
        self.clear()

    def clear(self) -> None:
        self._active_fingerprints.clear()
        self._timestamps.clear()
        self._cooldown_until.clear()

    def observe_text(
        self,
        raw_text: str,
        monotonic_time: float,
    ) -> ProactiveSuggestion | None:
        """Analyze sanitized OCR text and return a suggestion only on 3 distinct appearances."""
        if self._disabled:
            return None

        sanitized = redact_sensitive_text(raw_text, normalize_line_numbers=True)
        matched_kind: str | None = None
        matched_excerpt: str = ""
        for kind, pattern in _ERROR_PATTERNS:
            match = pattern.search(sanitized)
            if match is not None:
                matched_kind = kind
                # Keep smallest relevant excerpt around the match
                start = max(0, match.start() - 40)
                end = min(len(sanitized), match.end() + 160)
                matched_excerpt = sanitized[start:end].strip()
                break

        if matched_kind is None:
            # Error disappeared from screen: reset currently-visible set so a return counts as new.
            self._active_fingerprints.clear()
            return None

        fingerprint = hashlib.sha256(f"{matched_kind}:{matched_excerpt}".encode()).hexdigest()[:16]

        # If the exact same error is still on screen from previous frames, count only once.
        if fingerprint in self._active_fingerprints:
            return None

        self._active_fingerprints = {fingerprint}

        # Prune timestamps older than 10 minutes.
        window_start = monotonic_time - self.OCCURRENCE_WINDOW_SECONDS
        history = [t for t in self._timestamps.get(fingerprint, []) if t >= window_start]
        history.append(monotonic_time)
        self._timestamps[fingerprint] = history

        cooldown_end = self._cooldown_until.get(fingerprint, 0.0)
        if monotonic_time < cooldown_end:
            return None

        if len(history) >= self.TRIGGER_COUNT:
            self._cooldown_until[fingerprint] = monotonic_time + self.COOLDOWN_SECONDS
            return ProactiveSuggestion(
                fingerprint=fingerprint,
                error_kind=matched_kind,
                sanitized_excerpt=matched_excerpt,
                prompt_text="Indha error thirumba vandhirukku. Help venuma?",
            )

        return None
