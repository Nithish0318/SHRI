"""Main PySide6 window for SHRI (Phase 02 local slice)."""

from __future__ import annotations

import uuid
from collections.abc import Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QCloseEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from shri.application.handle_request import CommandResponse, RequestHandler
from shri.core.models import ProviderCapability, RequestOrigin, UserRequest
from shri.security.approvals import ApprovalTicket
from shri.services.lifecycle import AssistantController
from shri.ui.styles.tokens import DARK_CYAN_QSS
from shri.ui.views.dashboard_views import MemoryView, PrivacySettingsView, UsageView
from shri.ui.widgets.permission_dialog import PermissionDialog
from shri.ui.widgets.provider_selector import ProviderSelector
from shri.ui.widgets.status_badge import StatusBadge


class MainWindow(QMainWindow):
    """Compact dark-cyan SHRI window forwarding typed intents to RequestHandler."""

    state_updated = Signal(str)

    def __init__(
        self,
        *,
        controller: AssistantController,
        request_handler: RequestHandler,
        on_quit_requested: Callable[[], None],
        tray_available: bool = True,
    ) -> None:
        super().__init__()
        self._controller = controller
        self._handler = request_handler
        self._on_quit_requested = on_quit_requested
        self._tray_available = tray_available
        self._force_quit = False

        self.setWindowTitle("SHRI — Windows Desktop Assistant")
        self.setMinimumSize(640, 440)
        self.setStyleSheet(DARK_CYAN_QSS)

        central = QWidget(self)
        root = QVBoxLayout(central)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(10)

        # Header & permission indicators
        header = QHBoxLayout()
        title = QLabel("SHRI")
        title.setStyleSheet("font-size: 18px; font-weight: 700; color: #22D3EE;")
        header.addWidget(title)
        header.addStretch()

        self._state_badge = StatusBadge("IDLE", "ok")
        self._mic_badge = StatusBadge("MIC: MUTED", "neutral")
        self._screen_badge = StatusBadge("SCREEN: OFF", "neutral")
        self._cloud_badge = StatusBadge("OFFLINE", "neutral")
        header.addWidget(self._state_badge)
        header.addWidget(self._mic_badge)
        header.addWidget(self._screen_badge)
        header.addWidget(self._cloud_badge)
        root.addLayout(header)

        # Provider capability selector
        self._provider_selector = ProviderSelector()
        self._provider_selector.set_providers(
            [
                ProviderCapability(
                    provider_id="local_commands",
                    text=True,
                    offline=True,
                    billing_type="free_local",
                )
            ]
        )
        root.addWidget(self._provider_selector)

        # Tabbed dashboard (Chat, Memory, Usage, Privacy)
        tabs = QTabWidget()
        chat_tab = QWidget()
        chat_layout = QVBoxLayout(chat_tab)
        card = QFrame()
        card.setObjectName("surfaceCard")
        card_layout = QVBoxLayout(card)
        self._transcript = QTextEdit()
        self._transcript.setReadOnly(True)
        self._transcript.setPlaceholderText(
            "Type a command like 'open calculator', 'time', 'status', 'note ...', or 'help'."
        )
        card_layout.addWidget(self._transcript)
        chat_layout.addWidget(card, stretch=1)

        tabs.addTab(chat_tab, "Chat")
        tabs.addTab(MemoryView(on_refresh=lambda: []), "Memory")
        tabs.addTab(UsageView(), "Usage")
        tabs.addTab(
            PrivacySettingsView(
                on_toggle_mic=self._on_toggle_mic,
                on_pause_screen=self._on_pause_screen,
                on_toggle_reduced_motion=lambda _enabled: None,
            ),
            "Privacy & Settings",
        )
        root.addWidget(tabs, stretch=1)

        # Input row
        input_row = QHBoxLayout()
        self._input = QLineEdit()
        self._input.setPlaceholderText("Ask SHRI (e.g., Calculator open pannu)...")
        self._input.returnPressed.connect(self._submit_command)

        send_btn = QPushButton("Send")
        send_btn.setObjectName("primaryBtn")
        send_btn.clicked.connect(self._submit_command)

        stop_btn = QPushButton("Stop all")
        stop_btn.setObjectName("dangerBtn")
        stop_btn.clicked.connect(self._trigger_stop_all)

        input_row.addWidget(self._input, stretch=1)
        input_row.addWidget(send_btn)
        input_row.addWidget(stop_btn)
        root.addLayout(input_row)

        self.setCentralWidget(central)

        # Emergency stop shortcut
        self._stop_shortcut = QShortcut(QKeySequence("Ctrl+Alt+Shift+S"), self)
        self._stop_shortcut.setContext(Qt.ShortcutContext.ApplicationShortcut)
        self._stop_shortcut.activated.connect(self._trigger_stop_all)

    def _on_toggle_mic(self, muted: bool) -> None:
        self._controller.update_permissions(microphone_muted=muted)
        self.refresh_badges()

    def _on_pause_screen(self) -> None:
        self._controller.update_permissions(monitoring_mode="off")
        self.refresh_badges()

    def _approve_ticket(self, ticket: ApprovalTicket) -> bool:
        dialog = PermissionDialog(ticket, self)
        return dialog.exec() == int(QMessageBox.DialogCode.Accepted) or dialog.result() == 1

    def _submit_command(self) -> None:
        text = self._input.text().strip()
        if not text:
            return
        self._input.clear()
        self._transcript.append(f"<b>Nithish:</b> {text}")
        token = self._controller.new_request_token()
        req = UserRequest(
            request_id=uuid.uuid4().hex[:12],
            origin=RequestOrigin.TYPED,
            text=text,
            cancellation=token,
        )
        resp: CommandResponse = self._handler.handle(req, approval_callback=self._approve_ticket)
        self._transcript.append(f"<b>Shri:</b> {resp.reply_text}")

    def _trigger_stop_all(self) -> None:
        self._controller.stop_all("emergency_shortcut")
        self.refresh_badges()
        self._transcript.append("<i>[Stopped all active tasks, cleared approvals, mic muted.]</i>")

    def refresh_badges(self) -> None:
        perms = self._controller.permissions
        self._state_badge.set_status(self._controller.state.value, "ok")
        self._mic_badge.set_status(
            "MIC: MUTED" if perms.microphone_muted else "MIC: LIVE",
            "neutral" if perms.microphone_muted else "warn",
        )
        self._screen_badge.set_status(
            f"SCREEN: {perms.monitoring_mode.upper()}",
            "neutral" if perms.monitoring_mode == "off" else "warn",
        )
        self._cloud_badge.set_status(
            "CLOUD: ON" if perms.cloud_enabled else "OFFLINE",
            "warn" if perms.cloud_enabled else "neutral",
        )

    def mark_force_quit(self) -> None:
        self._force_quit = True

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._force_quit or not self._tray_available:
            event.accept()
            self._on_quit_requested()
            return
        event.ignore()
        self.hide()
        self._transcript.append(
            "<i>[Window hidden — SHRI remains active in the system tray. Use Quit to exit.]</i>"
        )
