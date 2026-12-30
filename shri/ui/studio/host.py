"""Qt WebEngine host window for the SHRI Studio UI."""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from PySide6.QtCore import QByteArray, QEvent, QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QCloseEvent, QColor, QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QMainWindow, QMessageBox, QVBoxLayout, QWidget

from shri.core.events import (
    DomainEvent,
    EventBus,
    PermissionChangedEvent,
    StateChangedEvent,
    StopAllEvent,
)
from shri.core.state import AssistantState
from shri.security.approvals import ApprovalTicket
from shri.security.policy import PermissionDecision
from shri.services.lifecycle import AssistantController
from shri.ui.studio.bridge import StudioBridge
from shri.ui.studio.presenter import StudioPresenter
from shri.ui.widgets.permission_dialog import PermissionDialog


def resolve_frontend_dist_dir() -> Path:
    """Locate bundled frontend/dist directory in source or PyInstaller frozen builds."""
    meipass = getattr(sys, "_MEIPASS", None)
    if isinstance(meipass, str):
        frozen_dist = Path(meipass) / "frontend" / "dist"
        if frozen_dist.exists():
            return frozen_dist
    return Path(__file__).resolve().parents[3] / "frontend" / "dist"


class RestrictedWebPage(QWebEnginePage):
    """QWebEnginePage that blocks arbitrary navigation and remote scripts."""

    def __init__(self, allowed_dev_origin: str | None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._allowed_dev_origin = allowed_dev_origin

    def acceptNavigationRequest(
        self,
        url: QUrl | str,
        nav_type: QWebEnginePage.NavigationType,  # noqa: N803
        is_main_frame: bool,
    ) -> bool:
        if not is_main_frame:
            return False
        qurl = url if isinstance(url, QUrl) else QUrl(url)
        scheme = qurl.scheme().lower()
        if scheme == "file":
            return True
        return bool(
            self._allowed_dev_origin and qurl.toString().startswith(self._allowed_dev_origin)
        )


class StudioWindow(QMainWindow):
    """Frameless-capable Qt WebEngine window hosting the interactive SHRI Studio UI."""

    _bus_event_received = Signal(str)
    _remote_reply_ready = Signal(str, str, str)
    _render_crashed = Signal()
    _approval_requested = Signal(object, object, object)

    def __init__(
        self,
        *,
        presenter: StudioPresenter,
        controller: AssistantController,
        event_bus: EventBus,
        on_quit_requested: Callable[[], None],
        on_fallback_classic: Callable[[], None] | None = None,
        tray_available: bool = True,
        dist_dir: Path | None = None,
    ) -> None:
        super().__init__()
        self._presenter = presenter
        self._controller = controller
        self._event_bus = event_bus
        self._on_quit_requested = on_quit_requested
        self._on_fallback_classic = on_fallback_classic
        self._tray_available = tray_available
        self._force_quit = False
        self._crash_count = 0
        self._bg_executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="shri-studio-route"
        )

        self.setWindowTitle("SHRI")
        self.setMinimumSize(640, 480)
        self.resize(1280, 800)
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowMinimizeButtonHint
            | Qt.WindowType.WindowMaximizeButtonHint
            | Qt.WindowType.WindowCloseButtonHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
        self.setStyleSheet("background-color: #08040C;")

        central = QWidget(self)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        dev_url = os.environ.get("SHRI_STUDIO_DEV_URL", "").strip() or None
        self._web = QWebEngineView(central)
        self._page = RestrictedWebPage(dev_url, self._web)
        self._page.setBackgroundColor(QColor("#08040C"))
        settings = self._page.settings()
        settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True)
        settings.setAttribute(
            QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, False
        )
        settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanOpenWindows, False)
        self._web.setPage(self._page)

        self._bridge = StudioBridge(
            get_snapshot=self._presenter.snapshot,
            on_send_text=self._handle_send_text,
            on_toggle_mic=self._handle_toggle_mic,
            on_set_monitoring=self._handle_set_monitoring,
            on_stop_all=self._handle_stop_all,
            on_select_provider=self._handle_select_provider,
            on_toggle_paid_api=self._handle_toggle_paid_api,
            on_save_api_key=self._handle_save_api_key,
            on_chatgpt_signin=self._handle_chatgpt_signin,
            on_chatgpt_disconnect=self._handle_chatgpt_disconnect,
            on_create_memory=self._handle_create_memory,
            on_delete_memory=self._handle_delete_memory,
            on_clear_conversation=self._handle_clear_conversation,
            on_update_appearance=self._handle_update_appearance,
            on_update_general=self._handle_update_general,
            on_window_action=self._handle_window_action,
            on_open_external=self._handle_open_external,
            on_update_voice=self._handle_update_voice,
            on_test_mic=self._handle_test_mic,
            on_test_speaker=self._handle_test_speaker,
            on_revoke_permission=self._handle_revoke_permission,
            on_revoke_all_permissions=self._handle_revoke_all_permissions,
            parent=self,
        )
        self._channel = QWebChannel(self._page)
        self._channel.registerObject("shriBridge", self._bridge)
        self._page.setWebChannel(self._channel)

        layout.addWidget(self._web)
        self.setCentralWidget(central)

        # Native emergency shortcut remains active even if WebEngine freezes
        self._stop_shortcut = QShortcut(QKeySequence("Ctrl+Alt+Shift+S"), self)
        self._stop_shortcut.setContext(Qt.ShortcutContext.ApplicationShortcut)
        self._stop_shortcut.activated.connect(self._handle_stop_all)

        # Connect internal thread-safe signals
        self._bus_event_received.connect(self._emit_snapshot_sync)
        self._remote_reply_ready.connect(self._on_remote_reply_ready)
        self._render_crashed.connect(self._on_render_process_crashed)
        self._approval_requested.connect(self._on_worker_approval_requested)
        self._page.renderProcessTerminated.connect(self._on_render_terminated)

        # Subscribe to EventBus
        self._unsubscribers = [
            self._event_bus.subscribe(StateChangedEvent, self._on_domain_event),
            self._event_bus.subscribe(PermissionChangedEvent, self._on_domain_event),
            self._event_bus.subscribe(StopAllEvent, self._on_domain_event),
        ]

        # 25 Hz audio envelope timer (paused when hidden/minimized)
        self._audio_timer = QTimer(self)
        self._audio_timer.setInterval(40)
        self._audio_timer.timeout.connect(self._tick_audio_levels)
        self._audio_timer.start()

        # Load frontend bundle
        resolved_dist = dist_dir or resolve_frontend_dist_dir()
        if dev_url:
            self._web.load(QUrl(dev_url))
        else:
            index_file = resolved_dist / "index.html"
            if index_file.exists():
                self._web.load(QUrl.fromLocalFile(str(index_file)))
            else:
                self._web.setHtml(
                    "<html><body style='background:#08040C;color:#fff;font-family:sans-serif;"
                    "display:flex;align-items:center;justify-content:center;height:100vh;'>"
                    "<div><h2>SHRI Studio UI bundle not found</h2>"
                    "<p>Run <code>npm run build</code> inside <code>frontend/</code> or launch "
                    "with <code>--classic-ui</code>.</p></div></body></html>"
                )

    def _on_domain_event(self, _event: DomainEvent) -> None:
        self._presenter.bump_revision()
        self._bus_event_received.emit("event")

    def _emit_snapshot_sync(self, _reason: str = "") -> None:
        snap = self._presenter.snapshot()
        self._bridge.snapshotChanged.emit(json.dumps(snap))

    def _tick_audio_levels(self) -> None:
        if not self.isVisible() or self.isMinimized():
            return
        state = self._controller.state
        perms = self._controller.permissions
        if perms.microphone_muted and state != AssistantState.SPEAKING:
            return
        levels = self._presenter.get_audio_levels()
        self._bridge.audioLevels.emit(json.dumps(levels))

    def _approve_ticket(self, ticket: ApprovalTicket) -> PermissionDecision:
        self._presenter.set_pending_approval(ticket)
        self._controller.set_state(AssistantState.WAITING_APPROVAL)
        self._emit_snapshot_sync("approval_pending")
        try:
            dialog = PermissionDialog(ticket, self)
            accepted = dialog.exec() == int(QMessageBox.DialogCode.Accepted) or dialog.result() == 1
            return dialog.decision if accepted else PermissionDecision.DENY
        finally:
            self._presenter.set_pending_approval(None)
            if self._controller.state == AssistantState.WAITING_APPROVAL:
                self._controller.set_state(AssistantState.IDLE)
            self._emit_snapshot_sync("approval_resolved")

    def _handle_send_text(self, text: str) -> dict[str, Any]:
        user_msg = self._presenter.add_user_message(text)
        self._emit_snapshot_sync("user_message")
        handled, reply_text, req, provider_id = self._presenter.handle_local_or_prepare_route(
            text,
            approval_callback=self._approve_ticket,
        )
        if handled:
            assistant_msg = self._presenter.add_assistant_message(
                reply_text, provider_id=provider_id, status="final"
            )
            self._emit_snapshot_sync("local_reply")
            return {"userMessage": user_msg, "assistantMessage": assistant_msg}

        self._controller.set_state(AssistantState.PROCESSING)
        pending_msg = self._presenter.add_assistant_message(
            "", provider_id=provider_id, status="streaming"
        )
        self._emit_snapshot_sync("routing_started")

        def _worker() -> None:
            try:
                reply = self._presenter.route_remote(req, provider_id)
                self._remote_reply_ready.emit(pending_msg["id"], provider_id, reply)
            except Exception as exc:
                self._remote_reply_ready.emit(pending_msg["id"], provider_id, f"Error: {exc}")

        self._bg_executor.submit(_worker)
        return {"userMessage": user_msg, "assistantMessage": pending_msg}

    def _on_remote_reply_ready(self, message_id: str, provider_id: str, reply: str) -> None:
        self._presenter.add_assistant_message(
            reply, provider_id=provider_id, message_id=message_id, status="final"
        )
        if self._controller.state == AssistantState.PROCESSING:
            self._controller.set_state(AssistantState.IDLE)
        self._emit_snapshot_sync("remote_reply")

    def _handle_toggle_mic(self, muted: bool | None) -> dict[str, Any]:
        new_muted = self._presenter.toggle_mic(muted)
        self._emit_snapshot_sync("mic_toggled")
        return {"microphoneMuted": new_muted}

    def _handle_set_monitoring(self, mode: str) -> dict[str, Any]:
        updated = self._presenter.set_monitoring_mode(mode)
        self._emit_snapshot_sync("monitoring_changed")
        return {"monitoringMode": updated}

    def _handle_stop_all(self) -> dict[str, Any]:
        count = self._presenter.stop_all("studio_stop_all")
        self._emit_snapshot_sync("stop_all")
        return {"invalidated": count}

    def _handle_select_provider(self, provider_id: str, model_id: str | None) -> dict[str, Any]:
        self._presenter.select_provider(provider_id, model_id)
        self._emit_snapshot_sync("provider_changed")
        return {"provider": provider_id}

    def _handle_toggle_paid_api(self, enabled: bool) -> dict[str, Any]:
        self._presenter.toggle_paid_api(enabled)
        self._emit_snapshot_sync("paid_api_toggled")
        return {"paidApiEnabled": enabled}

    def _handle_save_api_key(self, secret_name: str, value: str) -> dict[str, Any]:
        msg = self._presenter.save_api_key(secret_name, value)
        return {"message": msg}

    def _handle_chatgpt_signin(self) -> dict[str, Any]:
        msg = self._presenter.chatgpt_signin()
        self._emit_snapshot_sync("oauth_signin")
        return {"status": msg}

    def _handle_chatgpt_disconnect(self) -> dict[str, Any]:
        msg = self._presenter.chatgpt_disconnect()
        self._emit_snapshot_sync("oauth_disconnect")
        return {"status": msg}

    def _handle_revoke_permission(self, tool_id: str, scope_key: str) -> dict[str, Any]:
        res = self._presenter.revoke_permission(tool_id, scope_key)
        self._emit_snapshot_sync("permission_revoked")
        return res

    def _handle_revoke_all_permissions(self) -> dict[str, Any]:
        res = self._presenter.revoke_all_permissions()
        self._emit_snapshot_sync("permissions_revoked_all")
        return res

    def _handle_create_memory(self, title: str, body: str) -> dict[str, Any]:
        memories = self._presenter.create_memory(title, body)
        self._emit_snapshot_sync("memory_created")
        return {"memories": memories}

    def _handle_delete_memory(self, note_id: str) -> dict[str, Any]:
        memories = self._presenter.delete_memory(note_id)
        self._emit_snapshot_sync("memory_deleted")
        return {"memories": memories}

    def _handle_clear_conversation(self) -> dict[str, Any]:
        self._presenter.clear_conversation()
        self._emit_snapshot_sync("conversation_cleared")
        return {"cleared": True}

    def _handle_update_appearance(self, payload: dict[str, Any]) -> dict[str, Any]:
        appearance = self._presenter.update_appearance(payload)
        self._emit_snapshot_sync("appearance_updated")
        return {"appearance": appearance}

    def _handle_update_general(self, payload: dict[str, Any]) -> dict[str, Any]:
        general = self._presenter.update_general_settings(payload)
        self._emit_snapshot_sync("general_updated")
        return general

    def _handle_update_voice(self, payload: dict[str, Any]) -> dict[str, Any]:
        voice = self._presenter.update_voice_settings(payload)
        self._emit_snapshot_sync("voice_updated")
        return voice

    def _handle_test_mic(self) -> dict[str, Any]:
        return self._presenter.test_microphone()

    def _handle_test_speaker(self) -> dict[str, Any]:
        return self._presenter.test_speaker()

    def emit_snapshot_async(self, reason: str = "voice_update") -> None:
        """Thread-safe trigger to push the latest presenter snapshot to the WebChannel."""
        self._bus_event_received.emit(reason)

    def _on_worker_approval_requested(
        self, ticket: ApprovalTicket, done_event: object, result_box: list[PermissionDecision]
    ) -> None:
        import threading

        assert isinstance(done_event, threading.Event)
        try:
            result_box.append(self._approve_ticket(ticket))
        except Exception:
            result_box.append(PermissionDecision.DENY)
        finally:
            done_event.set()

    def approve_ticket_from_worker(self, ticket: ApprovalTicket) -> PermissionDecision:
        """Thread-safe approval prompt for background voice commands."""
        import threading

        done_event = threading.Event()
        result_box: list[PermissionDecision] = []
        self._approval_requested.emit(ticket, done_event, result_box)
        for _ in range(1200):
            if self._force_quit:
                break
            if done_event.wait(timeout=0.1):
                return result_box[0] if result_box else PermissionDecision.DENY
        return PermissionDecision.DENY

    def _handle_window_action(self, action: str) -> None:
        if action == "minimize":
            self.showMinimized()
        elif action == "maximize":
            if self.isMaximized():
                self.showNormal()
            else:
                self.showMaximized()
        elif action == "close":
            self.close()
        elif action == "drag":
            handle = self.windowHandle()
            if handle is not None:
                handle.startSystemMove()

    def _handle_open_external(self, url: str) -> bool:
        parsed = QUrl(url)
        if parsed.scheme().lower() not in ("http", "https"):
            return False
        return bool(QDesktopServices.openUrl(parsed))

    def _on_render_terminated(
        self, status: QWebEnginePage.RenderProcessTerminationStatus, _code: int
    ) -> None:
        if status != QWebEnginePage.RenderProcessTerminationStatus.NormalTerminationStatus:
            self._crash_count += 1
            self._render_crashed.emit()

    def _on_render_process_crashed(self) -> None:
        if self._crash_count >= 2 and self._on_fallback_classic is not None:
            self._on_fallback_classic()
            return
        self._web.reload()

    def refresh_badges(self) -> None:
        self._emit_snapshot_sync("refresh_badges")

    def mark_force_quit(self) -> None:
        self._force_quit = True

    def changeEvent(self, event: QEvent) -> None:
        if event.type() == QEvent.Type.WindowStateChange:
            if self.isMinimized():
                self._audio_timer.stop()
            else:
                self._audio_timer.start()
        super().changeEvent(event)

    def nativeEvent(
        self, event_type: QByteArray | bytes | bytearray | memoryview, message: int
    ) -> tuple[bool, int]:
        """Support native Windows 11 resize edges on the frameless window."""
        if (
            sys.platform == "win32"
            and event_type == b"windows_generic_MSG"
            and not self.isMaximized()
        ):
            try:
                import ctypes
                from ctypes import wintypes

                class MSG(ctypes.Structure):
                    _fields_ = [
                        ("hwnd", wintypes.HWND),
                        ("message", wintypes.UINT),
                        ("wParam", wintypes.WPARAM),
                        ("lParam", wintypes.LPARAM),
                        ("time", wintypes.DWORD),
                        ("pt", wintypes.POINT),
                    ]

                msg = MSG.from_address(int(message))
                if msg.message == 0x0084:  # WM_NCHITTEST
                    x = ctypes.c_short(msg.lParam & 0xFFFF).value
                    y = ctypes.c_short((msg.lParam >> 16) & 0xFFFF).value
                    geo = self.frameGeometry()
                    border = 8
                    left = x < geo.left() + border
                    right = x >= geo.right() - border
                    top = y < geo.top() + border
                    bottom = y >= geo.bottom() - border
                    if top and left:
                        return True, 13  # HTTOPLEFT
                    if top and right:
                        return True, 14  # HTTOPRIGHT
                    if bottom and left:
                        return True, 16  # HTBOTTOMLEFT
                    if bottom and right:
                        return True, 17  # HTBOTTOMRIGHT
                    if left:
                        return True, 10  # HTLEFT
                    if right:
                        return True, 11  # HTRIGHT
                    if top:
                        return True, 12  # HTTOP
                    if bottom:
                        return True, 15  # HTBOTTOM
            except Exception:
                pass
        res: Any = super().nativeEvent(event_type, message)
        return bool(res[0]), int(res[1])

    def closeEvent(self, event: QCloseEvent) -> None:
        if not self._force_quit and self._tray_available:
            event.ignore()
            self.hide()
            return
        self._force_quit = True
        self._audio_timer.stop()
        for unsub in self._unsubscribers:
            unsub()
        self._bg_executor.shutdown(wait=False, cancel_futures=True)
        self._on_quit_requested()
        event.accept()
