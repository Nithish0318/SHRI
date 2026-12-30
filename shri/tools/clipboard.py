"""Explicit-request-only clipboard reader tool (never background polled)."""

from __future__ import annotations

from collections.abc import Callable

from shri.core.models import ActionStatus
from shri.security.policy import RiskLevel
from shri.security.redaction import redact_sensitive_text
from shri.tools.registry import StrictToolArgs, ToolSpec


class ReadClipboardArgs(StrictToolArgs):
    """Arguments for explicit clipboard read (none required)."""


def default_win32_clipboard_reader() -> str:
    """Read text from the Windows clipboard without background polling."""
    try:
        import tkinter as tk

        root = tk.Tk()
        root.withdraw()
        try:
            text = root.clipboard_get()
        finally:
            root.destroy()
        return str(text)
    except Exception:
        return ""


def build_read_clipboard_tool(
    reader: Callable[[], str] = default_win32_clipboard_reader,
) -> ToolSpec:
    """Create the explicit clipboard read tool with injectable reader."""

    def _preview(_args: StrictToolArgs) -> str:
        return "Read current clipboard text (explicit request only)."

    def _execute(_args: StrictToolArgs) -> tuple[ActionStatus, str, str]:
        text = reader()
        sanitized = redact_sensitive_text(text)
        if not sanitized.strip():
            return ActionStatus.VERIFIED, "clipboard_empty", "Clipboard is empty."
        return ActionStatus.VERIFIED, "clipboard_read", f"Clipboard: {sanitized[:500]}"

    return ToolSpec(
        name="read_clipboard",
        description="Read clipboard text only when explicitly requested.",
        args_model=ReadClipboardArgs,
        risk=RiskLevel.MEDIUM_RISK,
        category="clipboard_read",
        timeout_seconds=3.0,
        preview=_preview,
        execute=_execute,
    )
