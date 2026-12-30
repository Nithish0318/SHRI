"""Redaction utilities for paths, emails, tokens, and sensitive strings."""

from __future__ import annotations

import re

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_WINDOWS_PATH_RE = re.compile(r"\b[A-Za-z]:\\(?:[^\\\s\"']+\\)*[^\\\s\"']+")
_POSIX_PATH_RE = re.compile(r"(?<![A-Za-z0-9:])/(?:Users|home|var|etc|tmp|opt)/[^\s\"']+")
_TOKEN_RE = re.compile(
    r"\b(?:sk-[A-Za-z0-9_-]{12,}|AIza[0-9A-Za-z_-]{20,}|ghp_[A-Za-z0-9]{20,}|Bearer\s+[A-Za-z0-9._-]{12,})\b"
)
_LINE_NUM_RE = re.compile(r"\bline\s+\d+\b", re.IGNORECASE)


def redact_sensitive_text(text: str, *, normalize_line_numbers: bool = False) -> str:
    """Strip emails, local file paths, and API tokens from text."""
    sanitized = _TOKEN_RE.sub("[REDACTED_TOKEN]", text)
    sanitized = _EMAIL_RE.sub("[REDACTED_EMAIL]", sanitized)
    sanitized = _WINDOWS_PATH_RE.sub("[REDACTED_PATH]", sanitized)
    sanitized = _POSIX_PATH_RE.sub("[REDACTED_PATH]", sanitized)
    if normalize_line_numbers:
        sanitized = _LINE_NUM_RE.sub("line <N>", sanitized)
    return sanitized
