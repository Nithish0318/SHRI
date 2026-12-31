"""Main PySide6 window for SHRI."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QCloseEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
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
from shri.security.policy import PermissionDecision
from shri.services.lifecycle import AssistantController
from shri.ui.styles.tokens import DARK_CYAN_QSS
from shri.ui.views.dashboard_views import MemoryView, PrivacySettingsView, UsageView
from shri.ui.widgets.permission_dialog import ApprovalWindow, PermissionDialog
from shri.ui.widgets.provider_selector import ProviderSelector
from shri.ui.widgets.status_badge import StatusBadge


class MainWindow(ApprovalWindow):
    """Compact dark-cyan SHRI window forwarding intents to local and routed intelligence."""

    state_updated = Signal(str)
    reply_ready = Signal(str)
    spoken_input = Signal(str)
    refresh_requested = Signal()

    def __init__(
        self,
        *,
        controller: AssistantController,
        request_handler: RequestHandler,
        on_quit_requested: Callable[[], None],
        tray_available: bool = True,
        provider_capabilities: list[ProviderCapability] | None = None,
        selected_provider: str = "local_commands",
        provider_models: dict[str, list[str]] | None = None,
        selected_models: dict[str, str] | None = None,
        paid_api_enabled: bool = False,
        on_route_request: Callable[[UserRequest, str], str] | None = None,
        on_model_changed: Callable[[str, str], None] | None = None,
        on_toggle_paid_api: Callable[[bool], None] | None = None,
        on_save_api_key: Callable[[str, str], str] | None = None,
        on_chatgpt_signin: Callable[[], str] | None = None,
        on_chatgpt_disconnect: Callable[[], str] | None = None,
        on_get_usage_summary: Callable[[], str] | None = None,
        on_manage_apps: Callable[[], None] | None = None,
        on_manage_access: Callable[[], None] | None = None,
        on_toggle_mic_callback: Callable[[bool], None] | None = None,
        initial_oauth_status: str = "Not connected",
    ) -> None:
        super().__init__()
        self._controller = controller
        self._handler = request_handler
        self._on_quit_requested = on_quit_requested
        self._tray_available = tray_available
        self._on_route_request = on_route_request
        self._on_get_usage_summary = on_get_usage_summary
        self._on_toggle_mic_callback = on_toggle_mic_callback
        self._force_quit = False
        self._bg_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="shri-ui-route")
        self.reply_ready.connect(self._append_provider_reply)
        self.refresh_requested.connect(self.refresh_badges)

        self.setWindowTitle("SHRI — Windows Desktop Assistant")
        self.setMinimumSize(680, 480)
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
        caps = provider_capabilities or [
            ProviderCapability(
                provider_id="local_commands",
                text=True,
                offline=True,
                billing_type="free_local",
            )
        ]
        self._provider_selector.set_providers(
            caps,
            selected_id=selected_provider,
            models_by_provider=provider_models,
            selected_models=selected_models,
        )
        if on_model_changed is not None:
            self._provider_selector.model_changed.connect(on_model_changed)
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
            "Type 'open calculator', 'time', 'status', 'note ...', or ask a question."
        )
        card_layout.addWidget(self._transcript)
        chat_layout.addWidget(card, stretch=1)

        self._usage_view = UsageView()
        tabs.addTab(chat_tab, "Chat")
        tabs.addTab(MemoryView(on_refresh=lambda: []), "Memory")
        tabs.addTab(self._usage_view, "Usage")
        tabs.addTab(
            PrivacySettingsView(
                on_toggle_mic=self._on_toggle_mic,
                on_pause_screen=self._on_pause_screen,
                on_toggle_reduced_motion=lambda _enabled: None,
                on_toggle_paid_api=on_toggle_paid_api,
                on_save_api_key=on_save_api_key,
                on_chatgpt_signin=on_chatgpt_signin,
                on_chatgpt_disconnect=on_chatgpt_disconnect,
                paid_api_enabled=paid_api_enabled,
                initial_oauth_status=initial_oauth_status,
            ),
            "Privacy & Settings",
        )
        if on_manage_apps:
            apps_button = QPushButton("Application Manager")
            apps_button.clicked.connect(on_manage_apps)
            header.addWidget(apps_button)
        if on_manage_access:
            access_button = QPushButton("Access and models")
            access_button.clicked.connect(on_manage_access)
            header.addWidget(access_button)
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

        self._stop_shortcut = QShortcut(QKeySequence("Ctrl+Alt+Shift+S"), self)
        self._stop_shortcut.setContext(Qt.ShortcutContext.ApplicationShortcut)
        self._stop_shortcut.activated.connect(self._trigger_stop_all)

    def _on_toggle_mic(self, muted: bool) -> None:
        if self._on_toggle_mic_callback is not None:
            self._on_toggle_mic_callback(muted)
        else:
            self._controller.update_permissions(microphone_muted=muted)
        self.refresh_badges()

    def _on_pause_screen(self) -> None:
        self._controller.update_permissions(monitoring_mode="off")
        self.refresh_badges()

    def _approve_ticket(self, ticket: ApprovalTicket) -> PermissionDecision:
        dialog = PermissionDialog(ticket, self)
        accepted = dialog.exec() == int(QMessageBox.DialogCode.Accepted) or dialog.result() == 1
        return dialog.decision if accepted else PermissionDecision.DENY

    def _append_provider_reply(self, text: str) -> None:
        self._transcript.append(f"<b>Shri:</b> {text}")
        if self._on_get_usage_summary is not None:
            self._usage_view.set_summary(self._on_get_usage_summary())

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
        provider_id = self._provider_selector.current_provider_id()
        resp: CommandResponse = self._handler.handle(
            req,
            approval_callback=self._approve_ticket,
            allow_ambiguous_clarification=(provider_id == "local_commands"),
            defer_desktop=self._on_route_request is not None,
        )
        if (
            resp.handled_locally
            or (provider_id == "local_commands" and not resp.deferred)
            or self._on_route_request is None
        ):
            self._transcript.append(f"<b>Shri:</b> {resp.reply_text}")
            return

        route_fn = self._on_route_request
        self._transcript.append(f"<i>[Routing to {provider_id}...]</i>")

        def _worker() -> None:
            reply = route_fn(req, provider_id)
            self.reply_ready.emit(reply)

        self._bg_executor.submit(_worker)

    def _trigger_stop_all(self) -> None:
        if self._on_toggle_mic_callback:
            self._on_toggle_mic_callback(True)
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
        self._bg_executor.shutdown(wait=False, cancel_futures=True)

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
