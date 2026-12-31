"""Typed presenter mapping SHRI backend services to the Studio UI without duplicating logic."""

from __future__ import annotations

import threading
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from shri.application.handle_request import CommandResponse, RequestHandler
from shri.config.settings import AppearanceSettings, Settings, SettingsStore, is_loopback_url
from shri.core.models import ProviderCapability, RequestOrigin, UserRequest
from shri.core.ports import NoteRepository, ReminderRepository
from shri.core.state import AssistantState
from shri.security.approvals import ApprovalTicket
from shri.security.permission_manager import ApprovalCallback, PermissionManager
from shri.services.lifecycle import AssistantController
from shri.services.usage import UsageTracker
from shri.voice.worker import VoiceService


class StudioPresenter:
    """Maps existing SHRI services and state into versioned JSON snapshots for the Studio UI."""

    def __init__(
        self,
        *,
        controller: AssistantController,
        request_handler: RequestHandler,
        settings_store: SettingsStore,
        get_settings: Callable[[], Settings],
        update_settings: Callable[[Settings], None],
        notes: NoteRepository,
        reminders: ReminderRepository,
        usage_tracker: UsageTracker,
        provider_capabilities: list[ProviderCapability],
        provider_models: dict[str, list[str]],
        selected_models: dict[str, str],
        on_route_request: Callable[[UserRequest, str], str] | None = None,
        on_model_changed: Callable[[str, str], None] | None = None,
        on_toggle_paid_api: Callable[[bool], None] | None = None,
        on_save_api_key: Callable[[str, str], str] | None = None,
        on_chatgpt_signin: Callable[[], str] | None = None,
        on_chatgpt_disconnect: Callable[[], str] | None = None,
        on_appearance_changed: Callable[[AppearanceSettings], None] | None = None,
        custom_label: Callable[[], str] | None = None,
        on_custom_model_changed: Callable[[str, str], None] | None = None,
        voice_service: VoiceService | None = None,
        permission_manager: PermissionManager | None = None,
        initial_oauth_status: str = "Not connected",
    ) -> None:
        self._controller = controller
        self._handler = request_handler
        self._settings_store = settings_store
        self._get_settings = get_settings
        self._update_settings = update_settings
        self._notes = notes
        self._reminders = reminders
        self._usage_tracker = usage_tracker
        self._capabilities = provider_capabilities
        self._provider_models = provider_models
        self._selected_models = selected_models
        self._on_route_request = on_route_request
        self._on_model_changed = on_model_changed
        self._on_toggle_paid_api = on_toggle_paid_api
        self._on_save_api_key = on_save_api_key
        self._on_chatgpt_signin = on_chatgpt_signin
        self._on_chatgpt_disconnect = on_chatgpt_disconnect
        self._on_appearance_changed = on_appearance_changed
        self._custom_label = custom_label
        self._on_custom_model_changed = on_custom_model_changed
        self._voice_service = voice_service
        self._permission_manager = permission_manager

        self._lock = threading.RLock()
        self._revision = 1
        self._oauth_status = initial_oauth_status
        self._conversation: list[dict[str, Any]] = []
        self._pending_approval: dict[str, Any] | None = None
        self._active_task: str | None = None
        self._last_error: str | None = None
        self._input_level = 0.0
        self._output_level = 0.0

    def bump_revision(self) -> int:
        with self._lock:
            self._revision += 1
            return self._revision

    def set_pending_approval(self, ticket: ApprovalTicket | None) -> None:
        with self._lock:
            if ticket is None:
                self._pending_approval = None
            else:
                self._pending_approval = {
                    "ticketId": ticket.approval_id,
                    "toolId": ticket.tool_id,
                    "previewText": ticket.preview_text,
                    "source": ticket.source,
                    "target": ticket.target,
                    "riskLevel": ticket.risk_level,
                    "scopeKey": ticket.scope_key,
                    "allowedDecisions": list(ticket.allowed_decisions),
                }
            self._revision += 1

    def set_active_task(self, task_name: str | None) -> None:
        with self._lock:
            self._active_task = task_name
            self._revision += 1

    def set_error(self, message: str | None) -> None:
        with self._lock:
            self._last_error = message
            self._revision += 1

    def set_audio_levels(self, input_level: float, output_level: float) -> None:
        with self._lock:
            self._input_level = max(0.0, min(1.0, float(input_level)))
            self._output_level = max(0.0, min(1.0, float(output_level)))

    def get_audio_levels(self) -> dict[str, Any]:
        with self._lock:
            return {
                "inputLevel": self._input_level,
                "outputLevel": self._output_level,
                "isApproximate": self._voice_service is None,
            }

    def _provider_label(self, provider_id: str, cloud_enabled: bool) -> str:
        if provider_id == "local_commands":
            return "Local mode"
        if provider_id == "ollama":
            return "Ollama (Local)"
        if provider_id == "chatgpt_plan":
            return "ChatGPT Plan" if cloud_enabled else "ChatGPT (Signed out)"
        if provider_id == "gemini":
            return "Gemini API" if cloud_enabled else "Gemini (Paid off)"
        if provider_id == "openai":
            return "OpenAI API" if cloud_enabled else "OpenAI (Paid off)"
        if provider_id == "custom":
            if self._custom_label and self._custom_label() != "Custom":
                return self._custom_label()
            settings = self._get_settings()
            if is_loopback_url(settings.custom_model_url):
                return "Custom (Local)"
            return "Custom Model"
        return provider_id

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            settings = self._get_settings()
            perms = self._controller.permissions
            state = self._controller.state
            muted = perms.microphone_muted or (
                self._voice_service is not None and not self._voice_service.capture.is_running
            )
            usage = self._usage_tracker.status()
            notes = self._notes.list_all()
            reminders = self._reminders.list_pending()

            providers_payload = []
            for cap in self._capabilities:
                pid = cap.provider_id
                providers_payload.append(
                    {
                        "id": pid,
                        "offline": cap.offline,
                        "billingType": cap.billing_type,
                        "text": cap.text,
                        "vision": cap.image,
                        "tools": cap.tools,
                        "models": self._provider_models.get(pid, []),
                        "selectedModel": self._selected_models.get(pid, ""),
                    }
                )

            return {
                "version": 1,
                "revision": self._revision,
                "owner": settings.owner,
                "assistant": settings.assistant,
                "language": settings.language,
                "timezone": settings.timezone,
                "connection": "offline" if state == AssistantState.OFFLINE else "ready",
                "provider": settings.provider,
                "providerLabel": self._provider_label(settings.provider, perms.cloud_enabled),
                "providers": providers_payload,
                "customModel": {
                    "url": settings.custom_model_url,
                    "modelName": settings.custom_model_name,
                },
                "assistantState": state.value,
                "permissions": {
                    "microphoneMuted": muted,
                    "monitoringMode": perms.monitoring_mode,
                    "cloudEnabled": perms.cloud_enabled,
                    "paidApiEnabled": settings.paid_api_enabled,
                },
                "oauthStatus": self._oauth_status,
                "usage": {
                    "totalEstimatedUsd": usage.total_estimated_usd,
                    "limitUsd": usage.limit_usd,
                    "ratio": usage.ratio,
                    "warningReached": usage.warning_reached,
                    "blocked": usage.blocked,
                    "displayTotal": usage.display_total,
                    "hasUnknown": "(+ unknown)" in usage.display_total,
                },
                "memories": [
                    {
                        "id": n.id,
                        "title": n.title,
                        "body": n.body,
                        "createdAt": n.created_at.isoformat(),
                    }
                    for n in notes
                ],
                "reminders": [
                    {
                        "id": r.id,
                        "message": r.message,
                        "dueUtc": r.due_utc.isoformat(),
                        "status": r.status,
                    }
                    for r in reminders
                ],
                "conversation": list(self._conversation),
                "appearance": settings.appearance.model_dump(mode="json"),
                "voice": {
                    "wakeWordEnabled": settings.wake_word_enabled,
                    "wakeWordModel": settings.wake_word_model,
                    "wakeWordSensitivity": settings.wake_word_sensitivity,
                    "audioInputDevice": settings.audio_input_device,
                    "audioOutputDevice": settings.audio_output_device,
                    "inputSensitivity": settings.input_sensitivity,
                    "ttsEnabled": settings.tts_enabled,
                    "ttsEngine": settings.tts_engine,
                    "ttsVoice": settings.tts_voice,
                    "ttsSpeed": settings.tts_speed,
                    "ttsVolume": settings.tts_volume,
                    "ttsPitch": settings.tts_pitch,
                    "ttsFemaleOnly": settings.tts_female_only,
                    "idleTimeoutSeconds": settings.voice_idle_timeout_seconds,
                    "geminiLiveEnabled": settings.gemini_live_enabled,
                    "geminiLiveVoice": settings.gemini_live_voice,
                    **(
                        self._voice_service.status()
                        if self._voice_service is not None
                        else {
                            "capturing": False,
                            "inputDevices": [],
                            "outputDevices": [],
                            "voices": [],
                            "ttsVoices": [],
                            "ttsEngines": [],
                            "ttsReady": True,
                            "ttsSelectedVoice": None,
                            "ttsSetupMessage": None,
                            "geminiLiveVoices": ["Aoede", "Kore", "Leda", "Zephyr"],
                            "tinyasrReady": False,
                            "tinyasrStatus": "Voice service not attached",
                            "wakeReady": False,
                            "wakeStatus": "Voice service not attached",
                            "geminiLiveConnected": False,
                        }
                    ),
                },
                "pendingApproval": self._pending_approval,
                "toolPermissions": (
                    self._permission_manager.list_permissions_state()
                    if self._permission_manager is not None
                    else {"policies": [], "storedApprovals": []}
                ),
                "activeTask": self._active_task,
                "lastError": self._last_error,
            }

    def add_user_message(self, text: str, message_id: str | None = None) -> dict[str, Any]:
        with self._lock:
            msg = {
                "id": message_id or uuid.uuid4().hex[:12],
                "role": "user",
                "text": text,
                "providerId": self._get_settings().provider,
                "timestamp": datetime.now(UTC).isoformat(),
                "status": "sent",
            }
            self._conversation.append(msg)
            self._revision += 1
            return msg

    def add_assistant_message(
        self,
        text: str,
        *,
        provider_id: str,
        message_id: str | None = None,
        status: str = "final",
    ) -> dict[str, Any]:
        with self._lock:
            msg_id = message_id or uuid.uuid4().hex[:12]
            for existing in self._conversation:
                if existing["id"] == msg_id:
                    existing["text"] = text
                    existing["status"] = status
                    existing["providerId"] = provider_id
                    self._revision += 1
                    return existing
            msg = {
                "id": msg_id,
                "role": "assistant",
                "text": text,
                "providerId": provider_id,
                "timestamp": datetime.now(UTC).isoformat(),
                "status": status,
            }
            self._conversation.append(msg)
            self._revision += 1
            return msg

    def handle_local_or_prepare_route(
        self,
        text: str,
        approval_callback: ApprovalCallback,
    ) -> tuple[bool, str, UserRequest, str]:
        """Run local RequestHandler; returns (handled, reply_text, request, provider_id)."""
        settings = self._get_settings()
        provider_id = settings.provider
        token = self._controller.new_request_token()
        req = UserRequest(
            request_id=uuid.uuid4().hex[:12],
            origin=RequestOrigin.TYPED,
            text=text,
            cancellation=token,
        )
        resp: CommandResponse = self._handler.handle(
            req,
            approval_callback=approval_callback,
            allow_ambiguous_clarification=(provider_id == "local_commands"),
            defer_desktop=self._on_route_request is not None,
        )
        if (
            resp.handled_locally
            or (provider_id == "local_commands" and not resp.deferred)
            or self._on_route_request is None
        ):
            self._controller.finish_request(token)
            return True, resp.reply_text, req, provider_id
        return False, "", req, provider_id

    def route_remote(self, req: UserRequest, provider_id: str) -> str:
        if self._on_route_request is None:
            return "No remote router configured."
        return self._on_route_request(req, provider_id)

    def clear_conversation(self) -> None:
        with self._lock:
            self._conversation.clear()
            self._revision += 1

    def toggle_mic(self, muted: bool | None = None) -> bool:
        current = self._controller.permissions.microphone_muted
        target = (not current) if muted is None else bool(muted)
        if self._voice_service is not None:
            if not target:
                ok, err = self._voice_service.start_listening()
                if not ok:
                    self.set_error(err or "Failed to start microphone.")
                    self.bump_revision()
                    return True
                self.bump_revision()
                return False
            self._voice_service.stop_listening()
            self.bump_revision()
            return True
        self._controller.update_permissions(microphone_muted=target)
        if not target and self._controller.state == AssistantState.IDLE:
            self._controller.set_state(AssistantState.LISTENING)
        elif target and self._controller.state == AssistantState.LISTENING:
            self._controller.set_state(AssistantState.IDLE)
        self.bump_revision()
        return target

    def set_monitoring_mode(self, mode: str) -> str:
        if mode not in ("off", "basic", "smart", "intelligent"):
            raise ValueError(f"Unsupported monitoring mode: {mode}")
        self._controller.update_permissions(monitoring_mode=mode)
        self.bump_revision()
        return mode

    def stop_all(self, reason: str = "studio_stop_all") -> int:
        if self._voice_service is not None:
            self._voice_service.interrupt(reason)
            self._voice_service.stop_listening()
        count = self._controller.stop_all(reason)
        with self._lock:
            self._active_task = None
            self._pending_approval = None
            self._input_level = 0.0
            self._output_level = 0.0
            self._revision += 1
        return count

    def select_provider(self, provider_id: str, model_id: str | None = None) -> None:
        valid_ids = {c.provider_id for c in self._capabilities}
        if provider_id not in valid_ids:
            raise ValueError(f"Unknown provider: {provider_id}")
        settings = self._get_settings()
        if provider_id in ("gemini", "openai") and not settings.paid_api_enabled:
            raise ValueError(f"Provider '{provider_id}' requires paid_api_enabled=true")
        updated = settings.model_copy(update={"provider": provider_id})
        self._settings_store.save(updated)
        self._update_settings(updated)
        if model_id:
            self._selected_models[provider_id] = model_id
            if self._on_model_changed is not None:
                self._on_model_changed(provider_id, model_id)
        self.bump_revision()

    def toggle_paid_api(self, enabled: bool) -> None:
        if self._on_toggle_paid_api is not None:
            self._on_toggle_paid_api(bool(enabled))
        self.bump_revision()

    def save_api_key(self, secret_name: str, value: str) -> str:
        if secret_name not in ("gemini_api_key", "openai_api_key", "custom_api_key"):
            raise ValueError("Unsupported secret key name")
        if not value.strip():
            raise ValueError("API key cannot be empty")
        if self._on_save_api_key is None:
            return "Credential vault unavailable."
        return self._on_save_api_key(secret_name, value.strip())

    def chatgpt_signin(self) -> str:
        msg = self._on_chatgpt_signin() if self._on_chatgpt_signin else "OAuth unavailable"
        with self._lock:
            self._oauth_status = msg
            self._revision += 1
        return msg

    def chatgpt_disconnect(self) -> str:
        msg = self._on_chatgpt_disconnect() if self._on_chatgpt_disconnect else "Disconnected"
        with self._lock:
            self._oauth_status = msg
            self._revision += 1
        return msg

    def create_memory(self, title: str, body: str) -> list[dict[str, Any]]:
        if self._controller.access.mode == "Read Only":
            raise ValueError("Read Only mode is enabled")
        clean_title = title.strip() or "Note"
        clean_body = body.strip()
        if not clean_body:
            raise ValueError("Memory body cannot be empty")
        self._notes.create(clean_title, clean_body)
        self.bump_revision()
        return self.snapshot()["memories"]  # type: ignore[no-any-return]

    def delete_memory(self, note_id: str) -> list[dict[str, Any]]:
        if self._controller.access.mode == "Read Only":
            raise ValueError("Read Only mode is enabled")
        self._notes.delete(note_id)
        self.bump_revision()
        return self.snapshot()["memories"]  # type: ignore[no-any-return]

    def update_appearance(self, payload: dict[str, Any]) -> dict[str, Any]:
        settings = self._get_settings()
        merged = {**settings.appearance.model_dump(mode="json"), **payload}
        validated = AppearanceSettings.model_validate(merged)
        updated = settings.model_copy(update={"appearance": validated})
        self._settings_store.save(updated)
        self._update_settings(updated)
        if self._on_appearance_changed is not None:
            self._on_appearance_changed(validated)
        self.bump_revision()
        return validated.model_dump(mode="json")

    def update_general_settings(self, payload: dict[str, Any]) -> dict[str, Any]:
        settings = self._get_settings()
        mapping = {
            "owner": "owner",
            "language": "language",
            "customModelUrl": "custom_model_url",
            "customModelName": "custom_model_name",
        }
        updates = {mapping[k]: v for k, v in payload.items() if k in mapping}
        if not updates:
            return {
                "owner": settings.owner,
                "language": settings.language,
                "customModelUrl": settings.custom_model_url,
                "customModelName": settings.custom_model_name,
            }
        updated = Settings.model_validate({**settings.model_dump(), **updates})
        self._settings_store.save(updated)
        self._update_settings(updated)
        if self._on_custom_model_changed is not None and (
            "custom_model_url" in updates or "custom_model_name" in updates
        ):
            self._on_custom_model_changed(updated.custom_model_url, updated.custom_model_name)
        if self._voice_service is not None:
            self._voice_service.apply_settings(updated)
        self.bump_revision()
        return {
            "owner": updated.owner,
            "language": updated.language,
            "customModelUrl": updated.custom_model_url,
            "customModelName": updated.custom_model_name,
        }

    def update_voice_settings(self, payload: dict[str, Any]) -> dict[str, Any]:
        settings = self._get_settings()
        mapping = {
            "wakeWordEnabled": "wake_word_enabled",
            "wakeWordModel": "wake_word_model",
            "wakeWordSensitivity": "wake_word_sensitivity",
            "audioInputDevice": "audio_input_device",
            "audioOutputDevice": "audio_output_device",
            "inputSensitivity": "input_sensitivity",
            "ttsEnabled": "tts_enabled",
            "ttsEngine": "tts_engine",
            "ttsVoice": "tts_voice",
            "ttsSpeed": "tts_speed",
            "ttsVolume": "tts_volume",
            "ttsPitch": "tts_pitch",
            "ttsFemaleOnly": "tts_female_only",
            "idleTimeoutSeconds": "voice_idle_timeout_seconds",
            "geminiLiveEnabled": "gemini_live_enabled",
            "geminiLiveVoice": "gemini_live_voice",
            "language": "language",
        }
        updates: dict[str, Any] = {}
        for js_key, py_key in mapping.items():
            if js_key in payload:
                updates[py_key] = payload[js_key]
        if updates:
            settings = settings.model_copy(update=updates)
            self._settings_store.save(settings)
            self._update_settings(settings)
            if self._voice_service is not None:
                self._voice_service.apply_settings(settings)
        self.bump_revision()
        return self.snapshot()["voice"]  # type: ignore[no-any-return]

    def test_microphone(self) -> dict[str, Any]:
        if self._voice_service is None:
            return {"ok": False, "error": "Voice service unavailable."}
        return self._voice_service.test_microphone()

    def test_speaker(self) -> dict[str, Any]:
        if self._voice_service is None:
            return {"ok": False, "error": "Voice service unavailable."}
        return self._voice_service.test_speaker()

    def revoke_permission(self, tool_id: str, scope_key: str) -> dict[str, Any]:
        if self._permission_manager is None:
            return {"revoked": False, "toolPermissions": {"policies": [], "storedApprovals": []}}
        revoked = self._permission_manager.revoke_approval(tool_id, scope_key)
        self.bump_revision()
        return {
            "revoked": revoked,
            "toolPermissions": self._permission_manager.list_permissions_state(),
        }

    def revoke_all_permissions(self) -> dict[str, Any]:
        if self._permission_manager is None:
            return {"count": 0, "toolPermissions": {"policies": [], "storedApprovals": []}}
        count = self._permission_manager.revoke_all_approvals()
        self.bump_revision()
        return {
            "count": count,
            "toolPermissions": self._permission_manager.list_permissions_state(),
        }
