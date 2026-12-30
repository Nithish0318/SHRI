"""Tests for Studio UI settings, presenter, bridge, and packaging parity."""

from __future__ import annotations

import json
from pathlib import Path

from shri.bootstrap import create_app_context
from shri.config.settings import AppearanceSettings, SettingsStore
from shri.core.models import ProviderCapability
from shri.core.state import AssistantState
from shri.ui.studio.bridge import StudioBridge
from shri.ui.studio.presenter import StudioPresenter


def test_appearance_settings_default_and_corruption_recovery(tmp_runtime_dir: Path) -> None:
    store = SettingsStore(tmp_runtime_dir / "settings.json")
    loaded = store.load()
    assert loaded.appearance.theme == "digital-soul"
    assert loaded.appearance.quality == "auto"
    assert loaded.appearance.motion_speed == 1.0
    assert loaded.appearance.reduced_motion is False
    assert loaded.appearance.accent_override is None

    # Corrupt only the appearance block; other user preferences must survive.
    raw = json.loads(store.path.read_text(encoding="utf-8"))
    raw["owner"] = "Arun"
    raw["appearance"] = {"theme": "invalid_theme", "motion_speed": 999}
    store.path.write_text(json.dumps(raw), encoding="utf-8")

    recovered = store.load()
    assert recovered.owner == "Arun"
    assert recovered.appearance == AppearanceSettings()


def test_studio_presenter_snapshot_and_actions(tmp_runtime_dir: Path) -> None:
    ctx = create_app_context(tmp_runtime_dir)
    try:
        settings_box = [ctx.settings]
        presenter = StudioPresenter(
            controller=ctx.controller,
            request_handler=ctx.request_handler,
            settings_store=ctx.settings_store,
            get_settings=lambda: settings_box[0],
            update_settings=lambda s: settings_box.__setitem__(0, s),
            notes=ctx.notes,
            reminders=ctx.reminders,
            usage_tracker=ctx.usage_tracker,
            provider_capabilities=[
                ProviderCapability(
                    provider_id="local_commands",
                    text=True,
                    offline=True,
                    billing_type="free_local",
                )
            ],
            provider_models={},
            selected_models={},
        )

        snap = presenter.snapshot()
        assert snap["version"] == 1
        assert snap["owner"] == "Nithish"
        assert snap["appearance"]["theme"] == "digital-soul"
        assert snap["permissions"]["microphoneMuted"] is True

        # Toggle mic
        muted = presenter.toggle_mic(False)
        assert muted is False
        assert ctx.controller.state == AssistantState.LISTENING

        # Local command dispatch
        handled, reply, _req, _pid = presenter.handle_local_or_prepare_route(
            "time", approval_callback=lambda _t: True
        )
        assert handled is True
        assert reply

        # Create and delete memory
        memories = presenter.create_memory("Test", "Remember this")
        assert len(memories) == 1
        memories = presenter.delete_memory(memories[0]["id"])
        assert len(memories) == 0

        # Update appearance and verify persistence
        updated_app = presenter.update_appearance({"theme": "neural-orb", "quality": "low"})
        assert updated_app["theme"] == "neural-orb"
        assert ctx.settings_store.load().appearance.theme == "neural-orb"

        # Stop all resets permissions and state
        presenter.stop_all("test_stop")
        assert ctx.controller.permissions.microphone_muted is True
        assert ctx.controller.state == AssistantState.IDLE
    finally:
        ctx.shutdown()


def test_studio_bridge_validates_inputs(tmp_runtime_dir: Path) -> None:
    ctx = create_app_context(tmp_runtime_dir)
    try:
        bridge = StudioBridge(
            get_snapshot=lambda: {"revision": 1},
            on_send_text=lambda t: {"echo": t},
            on_toggle_mic=lambda m: {"microphoneMuted": bool(m)},
            on_set_monitoring=lambda m: {"monitoringMode": m},
            on_stop_all=lambda: {"invalidated": 0},
            on_select_provider=lambda p, _m: {"provider": p},
            on_toggle_paid_api=lambda e: {"paidApiEnabled": e},
            on_save_api_key=lambda k, _v: {"message": k},
            on_chatgpt_signin=lambda: {"status": "ok"},
            on_chatgpt_disconnect=lambda: {"status": "off"},
            on_create_memory=lambda t, _b: {"title": t},
            on_delete_memory=lambda _id: {"deleted": True},
            on_clear_conversation=lambda: {"cleared": True},
            on_update_appearance=lambda a: a,
            on_update_general=lambda g: g,
            on_window_action=lambda _a: None,
            on_open_external=lambda u: u.startswith("https://"),
        )

        empty_res = json.loads(bridge.sendText("   "))
        assert empty_res["ok"] is False

        ok_res = json.loads(bridge.sendText("time"))
        assert ok_res["ok"] is True
        assert ok_res["data"]["echo"] == "time"

        assert bridge.openExternalUrl("https://example.com") is True
        assert bridge.openExternalUrl("file:///C:/Windows/System32/calc.exe") is False
    finally:
        ctx.shutdown()
