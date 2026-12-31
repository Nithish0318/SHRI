"""QWebChannel bridge exposing allowlisted SHRI actions and signals to the Studio UI."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, Signal, Slot


class StudioBridge(QObject):
    """Allowlisted QWebChannel object for the bundled Studio frontend."""

    snapshotChanged = Signal(str)
    stateChanged = Signal(str)
    messageUpdated = Signal(str)
    audioLevels = Signal(str)
    errorRaised = Signal(str)
    approvalChanged = Signal(str)

    def __init__(
        self,
        *,
        get_snapshot: Callable[[], dict[str, Any]],
        on_send_text: Callable[[str], dict[str, Any]],
        on_toggle_mic: Callable[[bool | None], dict[str, Any]],
        on_set_monitoring: Callable[[str], dict[str, Any]],
        on_stop_all: Callable[[], dict[str, Any]],
        on_select_provider: Callable[[str, str | None], dict[str, Any]],
        on_toggle_paid_api: Callable[[bool], dict[str, Any]],
        on_save_api_key: Callable[[str, str], dict[str, Any]],
        on_chatgpt_signin: Callable[[], dict[str, Any]],
        on_chatgpt_disconnect: Callable[[], dict[str, Any]],
        on_create_memory: Callable[[str, str], dict[str, Any]],
        on_delete_memory: Callable[[str], dict[str, Any]],
        on_clear_conversation: Callable[[], dict[str, Any]],
        on_update_appearance: Callable[[dict[str, Any]], dict[str, Any]],
        on_update_general: Callable[[dict[str, Any]], dict[str, Any]],
        on_window_action: Callable[[str], None],
        on_open_external: Callable[[str], bool],
        on_manage_apps: Callable[[], None] | None = None,
        on_manage_access: Callable[[], None] | None = None,
        on_update_voice: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
        on_test_mic: Callable[[], dict[str, Any]] | None = None,
        on_test_speaker: Callable[[], dict[str, Any]] | None = None,
        on_revoke_permission: Callable[[str, str], dict[str, Any]] | None = None,
        on_revoke_all_permissions: Callable[[], dict[str, Any]] | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._get_snapshot = get_snapshot
        self._on_send_text = on_send_text
        self._on_toggle_mic = on_toggle_mic
        self._on_set_monitoring = on_set_monitoring
        self._on_stop_all = on_stop_all
        self._on_select_provider = on_select_provider
        self._on_toggle_paid_api = on_toggle_paid_api
        self._on_save_api_key = on_save_api_key
        self._on_chatgpt_signin = on_chatgpt_signin
        self._on_chatgpt_disconnect = on_chatgpt_disconnect
        self._on_create_memory = on_create_memory
        self._on_delete_memory = on_delete_memory
        self._on_clear_conversation = on_clear_conversation
        self._on_update_appearance = on_update_appearance
        self._on_update_general = on_update_general
        self._on_window_action = on_window_action
        self._on_open_external = on_open_external
        self._on_manage_apps = on_manage_apps
        self._on_manage_access = on_manage_access
        self._on_update_voice = on_update_voice
        self._on_test_mic = on_test_mic
        self._on_test_speaker = on_test_speaker
        self._on_revoke_permission = on_revoke_permission
        self._on_revoke_all_permissions = on_revoke_all_permissions

    def _safe_call(self, fn: Callable[[], dict[str, Any]]) -> str:
        try:
            return json.dumps({"ok": True, "data": fn()})
        except Exception as exc:
            from pydantic import ValidationError

            from shri.security.redaction import redact_sensitive_text

            if isinstance(exc, ValidationError):
                message = "Invalid settings. Check the input fields and endpoint."
            elif isinstance(exc, ValueError):
                message = redact_sensitive_text(str(exc))
            else:
                message = "Unable to complete this operation."
            return json.dumps({"ok": False, "error": message})

    @Slot(result=str)
    def getSnapshot(self) -> str:
        return self._safe_call(self._get_snapshot)

    @Slot(str, result=str)
    def sendText(self, text: str) -> str:
        clean = text.strip()
        if not clean:
            return json.dumps({"ok": False, "error": "Empty message"})
        return self._safe_call(lambda: self._on_send_text(clean))

    @Slot(str, result=str)
    def toggleMic(self, muted_json: str) -> str:
        def _run() -> dict[str, Any]:
            if muted_json == "toggle":
                return self._on_toggle_mic(None)
            parsed = json.loads(muted_json)
            if not isinstance(parsed, bool):
                raise ValueError("Expected boolean or 'toggle'")
            return self._on_toggle_mic(parsed)

        return self._safe_call(_run)

    @Slot(str, result=str)
    def setMonitoringMode(self, mode: str) -> str:
        return self._safe_call(lambda: self._on_set_monitoring(mode))

    @Slot(result=str)
    def stopAll(self) -> str:
        return self._safe_call(self._on_stop_all)

    @Slot(str, str, result=str)
    def selectProvider(self, provider_id: str, model_id: str) -> str:
        return self._safe_call(lambda: self._on_select_provider(provider_id, model_id or None))

    @Slot(bool, result=str)
    def togglePaidApi(self, enabled: bool) -> str:
        return self._safe_call(lambda: self._on_toggle_paid_api(bool(enabled)))

    @Slot(str, str, result=str)
    def saveApiKey(self, secret_name: str, value: str) -> str:
        return self._safe_call(lambda: self._on_save_api_key(secret_name, value))

    @Slot(result=str)
    def chatgptSignin(self) -> str:
        return self._safe_call(self._on_chatgpt_signin)

    @Slot(result=str)
    def chatgptDisconnect(self) -> str:
        return self._safe_call(self._on_chatgpt_disconnect)

    @Slot(str, str, result=str)
    def createMemory(self, title: str, body: str) -> str:
        return self._safe_call(lambda: self._on_create_memory(title, body))

    @Slot(str, result=str)
    def deleteMemory(self, note_id: str) -> str:
        return self._safe_call(lambda: self._on_delete_memory(note_id))

    @Slot(result=str)
    def clearConversation(self) -> str:
        return self._safe_call(self._on_clear_conversation)

    @Slot(str, result=str)
    def updateAppearance(self, payload_json: str) -> str:
        def _run() -> dict[str, Any]:
            data = json.loads(payload_json)
            if not isinstance(data, dict):
                raise ValueError("Appearance payload must be a JSON object")
            return self._on_update_appearance(data)

        return self._safe_call(_run)

    @Slot(str, result=str)
    def updateGeneralSettings(self, payload_json: str) -> str:
        def _run() -> dict[str, Any]:
            data = json.loads(payload_json)
            if not isinstance(data, dict):
                raise ValueError("Settings payload must be a JSON object")
            return self._on_update_general(data)

        return self._safe_call(_run)

    @Slot(str, result=str)
    def updateVoiceSettings(self, payload_json: str) -> str:
        def _run() -> dict[str, Any]:
            if self._on_update_voice is None:
                raise RuntimeError("Voice settings handler unavailable")
            data = json.loads(payload_json)
            if not isinstance(data, dict):
                raise ValueError("Voice settings payload must be a JSON object")
            return self._on_update_voice(data)

        return self._safe_call(_run)

    @Slot(result=str)
    def manageApps(self) -> str:
        def show() -> dict[str, Any]:
            if self._on_manage_apps is None:
                raise RuntimeError("Application Manager requires the desktop app.")
            self._on_manage_apps()
            return {}

        return self._safe_call(show)

    @Slot(result=str)
    def manageAccess(self) -> str:
        def show() -> dict[str, Any]:
            if self._on_manage_access is None:
                raise RuntimeError("Access and models requires the desktop app.")
            self._on_manage_access()
            return {}

        return self._safe_call(show)

    @Slot(result=str)
    def testMicrophone(self) -> str:
        def _run() -> dict[str, Any]:
            if self._on_test_mic is None:
                return {"ok": False, "error": "Microphone test handler unavailable"}
            return self._on_test_mic()

        return self._safe_call(_run)

    @Slot(result=str)
    def testSpeaker(self) -> str:
        def _run() -> dict[str, Any]:
            if self._on_test_speaker is None:
                return {"ok": False, "error": "Speaker test handler unavailable"}
            return self._on_test_speaker()

        return self._safe_call(_run)

    @Slot(str)
    def windowAction(self, action: str) -> None:
        if action in ("minimize", "maximize", "close", "drag"):
            self._on_window_action(action)

    @Slot(str, result=bool)
    def openExternalUrl(self, url: str) -> bool:
        return self._on_open_external(url)

    @Slot(str, str, result=str)
    def revokePermission(self, tool_id: str, scope_key: str) -> str:
        def _run() -> dict[str, Any]:
            if self._on_revoke_permission is None:
                raise RuntimeError("Permission revocation handler unavailable")
            return self._on_revoke_permission(tool_id, scope_key)

        return self._safe_call(_run)

    @Slot(result=str)
    def revokeAllPermissions(self) -> str:
        def _run() -> dict[str, Any]:
            if self._on_revoke_all_permissions is None:
                raise RuntimeError("Permission revocation handler unavailable")
            return self._on_revoke_all_permissions()

        return self._safe_call(_run)
