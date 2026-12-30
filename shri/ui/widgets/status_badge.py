"""Reusable StatusBadge widget."""

from __future__ import annotations

from PySide6.QtWidgets import QLabel

from shri.ui.styles.tokens import BORDER_SUBTLE, STATUS_DANGER, STATUS_OK, STATUS_WARN, TEXT_MUTED


class StatusBadge(QLabel):
    """Compact pill badge showing a status label and semantic tone."""

    _TONE_COLORS = {
        "ok": STATUS_OK,
        "warn": STATUS_WARN,
        "danger": STATUS_DANGER,
        "neutral": TEXT_MUTED,
    }

    def __init__(self, label: str, tone: str = "neutral") -> None:
        super().__init__(label)
        self.set_status(label, tone)

    def set_status(self, label: str, tone: str = "neutral") -> None:
        color = self._TONE_COLORS.get(tone, TEXT_MUTED)
        self.setText(label)
        self.setStyleSheet(
            f"padding: 3px 8px; border-radius: 9px; "
            f"border: 1px solid {BORDER_SUBTLE}; color: {color}; font-size: 11px;"
        )
