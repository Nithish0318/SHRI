"""Modular dashboard tab views (Memory, Tasks, Usage, Privacy Settings)."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class MemoryView(QWidget):
    """Displays approved facts with refresh/clear controls (no SQL inside widget)."""

    def __init__(self, on_refresh: Callable[[], list[str]], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._on_refresh = on_refresh
        layout = QVBoxLayout(self)
        self._list = QListWidget()
        refresh_btn = QPushButton("Refresh Approved Memories")
        refresh_btn.clicked.connect(self.reload)
        layout.addWidget(QLabel("Approved Long-Term Facts (Explicitly Saved Only)"))
        layout.addWidget(self._list, stretch=1)
        layout.addWidget(refresh_btn)

    def reload(self) -> None:
        self._list.clear()
        self._list.addItems(self._on_refresh())


class UsageView(QWidget):
    """Displays estimated provider usage and budget status."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        self._summary = QLabel("Local-only mode: $0.0000 estimated spend.")
        self._summary.setWordWrap(True)
        layout.addWidget(QLabel("Usage & Local Budget Guardrails"))
        layout.addWidget(self._summary)
        layout.addStretch()

    def set_summary(self, text: str) -> None:
        self._summary.setText(text)


class PrivacySettingsView(QWidget):
    """Explicit revocable toggles for mic, screen, cloud, and reduced motion."""

    def __init__(
        self,
        *,
        on_toggle_mic: Callable[[bool], None],
        on_pause_screen: Callable[[], None],
        on_toggle_reduced_motion: Callable[[bool], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)

        self._mic_check = QCheckBox("Mute Microphone (Recommended on startup)")
        self._mic_check.setChecked(True)
        self._mic_check.toggled.connect(on_toggle_mic)

        self._motion_check = QCheckBox("Reduced Motion")
        self._motion_check.setChecked(True)
        self._motion_check.toggled.connect(on_toggle_reduced_motion)

        pause_row = QHBoxLayout()
        pause_btn = QPushButton("Pause Screen Monitoring (Set Off)")
        pause_btn.clicked.connect(on_pause_screen)
        pause_row.addWidget(pause_btn)
        pause_row.addStretch()

        layout.addWidget(QLabel("Privacy & Accessibility Controls"))
        layout.addWidget(self._mic_check)
        layout.addWidget(self._motion_check)
        layout.addLayout(pause_row)
        layout.addStretch()
