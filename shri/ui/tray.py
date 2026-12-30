"""System tray integration for SHRI."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon, QWidget


def build_default_tray_icon() -> QIcon:
    """Create a crisp cyan-on-dark programmatic icon when no .ico file is loaded."""
    pixmap = QPixmap(32, 32)
    pixmap.fill(QColor("#0B1117"))
    painter = QPainter(pixmap)
    painter.setBrush(QColor("#22D3EE"))
    painter.setPen(QColor("#22D3EE"))
    painter.drawEllipse(6, 6, 20, 20)
    painter.end()
    return QIcon(pixmap)


class ShriTray(QSystemTrayIcon):
    """System tray menu exposing Talk, Mute mic, Pause screen, Stop all, Settings, Quit."""

    def __init__(
        self,
        *,
        on_show: Callable[[], None],
        on_talk: Callable[[], None],
        on_toggle_mute: Callable[[], None],
        on_pause_screen: Callable[[], None],
        on_stop_all: Callable[[], None],
        on_settings: Callable[[], None],
        on_quit: Callable[[], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(build_default_tray_icon(), parent)
        self.setToolTip("SHRI Assistant (Local / Mic Muted / Screen Off)")

        menu = QMenu(parent)
        self._open_action = QAction("Open SHRI", menu)
        self._open_action.triggered.connect(on_show)
        menu.addAction(self._open_action)

        self._talk_action = QAction("Talk", menu)
        self._talk_action.triggered.connect(on_talk)
        menu.addAction(self._talk_action)

        self._mute_action = QAction("Mute mic (On)", menu)
        self._mute_action.triggered.connect(on_toggle_mute)
        menu.addAction(self._mute_action)

        self._pause_screen_action = QAction("Pause screen", menu)
        self._pause_screen_action.triggered.connect(on_pause_screen)
        menu.addAction(self._pause_screen_action)

        menu.addSeparator()

        self._stop_all_action = QAction("Stop all (Ctrl+Alt+Shift+S)", menu)
        self._stop_all_action.triggered.connect(on_stop_all)
        menu.addAction(self._stop_all_action)

        self._settings_action = QAction("Settings", menu)
        self._settings_action.triggered.connect(on_settings)
        menu.addAction(self._settings_action)

        menu.addSeparator()

        self._quit_action = QAction("Quit", menu)
        self._quit_action.triggered.connect(on_quit)
        menu.addAction(self._quit_action)

        self.setContextMenu(menu)

    def update_permission_labels(self, *, mic_muted: bool, monitoring_mode: str) -> None:
        self._mute_action.setText(f"Mute mic ({'On' if mic_muted else 'Off'})")
        self.setToolTip(
            f"SHRI | Mic: {'Muted' if mic_muted else 'Live'} | Screen: {monitoring_mode}"
        )
