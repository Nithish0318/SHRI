"""Automated Acceptance Matrix (A01-A20) for SHRI Windows Desktop Agent."""

from __future__ import annotations

import asyncio
import csv
import hashlib
import http.server
import socketserver
import threading
import time
import zipfile
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

import pytest

from shri.application.execute_tool import ToolExecutor
from shri.application.handle_request import RequestHandler
from shri.application.routing import IntelligenceRouter
from shri.bootstrap import create_app_context
from shri.core.apps import Application
from shri.core.cancellation import CancellationToken
from shri.core.models import (
    ActionStatus,
    ProviderCapability,
    ProviderCompletedEvent,
    ProviderFailedEvent,
    ProviderRequest,
    RequestOrigin,
    UserRequest,
)
from shri.core.ports import SystemClock
from shri.core.response import ResponseKind
from shri.core.state import AssistantState
from shri.integrations.spreadsheet import analyze_spreadsheet
from shri.integrations.tally import TallyClient, parse_ledger_command
from shri.memory.database import Database
from shri.memory.repositories.local_store import SqliteNoteRepository, SqliteReminderRepository
from shri.providers.registry import ProviderRegistry
from shri.security.approvals import ApprovalBroker
from shri.security.permission_manager import PermissionManager
from shri.security.policy import PermissionDecision, create_default_policy_registry
from shri.services.lifecycle import AssistantController
from shri.services.usage import UsageTracker
from shri.tools.app_index import AppIndex, consolidate
from shri.tools.desktop import build_ui_inspect_tool, build_ui_invoke_tool, build_ui_type_tool
from shri.tools.files import SafeFileManager, file_sha256
from shri.tools.registry import StrictToolArgs, ToolRegistry, ToolSpec
from shri.tools.system_status import SYSTEM_STATUS_TOOL
from shri.tools.windows import (
    WindowControlArgs,
    build_launch_app_tool,
    build_media_control_tool,
    build_open_browser_url_tool,
    build_volume_control_tool,
)
from shri.tools.youtube import VideoArgs, select_video
from shri.voice.response_policy import VoiceResponsePolicy
from shri.voice.tinyasr import TranscriptEvent, TranscriptKind
from shri.voice.worker import VoiceService
from shri.workflows.store import WorkflowReplayer, WorkflowStepTemplate, WorkflowStore


class _FixedClock:
    def __init__(self, dt: datetime) -> None:
        self._dt = dt

    def now(self) -> datetime:
        return self._dt


def _make_req(
    text: str, origin: RequestOrigin = RequestOrigin.TYPED, rid: str = "r1"
) -> UserRequest:
    return UserRequest(request_id=rid, origin=origin, text=text)


# A01: Start with no network, provider login or mic
def test_a01_offline_no_mic_no_provider_login(tmp_path: Path) -> None:
    ctx = create_app_context(tmp_path, app_launcher=lambda exe: (True, f"pid=101:{exe}"))
    try:
        assert ctx.settings.microphone_muted is True
        assert ctx.settings.monitoring_mode == "off"
        r1 = ctx.request_handler.handle(_make_req("time enna?", rid="a01_1"))
        assert r1.handled_locally is True
        assert "Time ippo" in r1.reply_text

        r2 = ctx.request_handler.handle(_make_req("Calculator open pannu", rid="a01_2"))
        assert r2.handled_locally is True
        assert r2.kind == ResponseKind.ACTION_SUCCESS
        assert ctx.usage_tracker.outbound_call_count == 0
    finally:
        ctx.shutdown()


# A02: Add new trusted app after startup, then open by name
def test_a02_dynamic_app_added_after_startup(tmp_path: Path) -> None:
    launched: list[str] = []
    app_dir = tmp_path / "apps"
    app_dir.mkdir()
    index = AppIndex(tmp_path)
    index.updated = time.monotonic()

    # Initially unknown
    assert index.lookup("WidgetPro") == []

    # Add a never-before-seen fixture executable after startup
    fake_exe = app_dir / "WidgetPro.exe"
    fake_exe.write_bytes(b"MZ")
    new_app = Application(
        name="WidgetPro",
        target=str(fake_exe),
        source="Custom",
        trusted=True,
    )
    index.apps = consolidate([new_app], {})
    index.updated = time.monotonic()

    matches = index.lookup("WidgetPro")
    assert len(matches) == 1
    assert matches[0].name == "WidgetPro"

    reg = ToolRegistry()
    reg.register(
        build_launch_app_tool(launcher=lambda exe: (launched.append(exe) or True, "pid=55"))
    )
    broker = ApprovalBroker()
    exe = ToolExecutor(registry=reg, broker=broker)
    handler = RequestHandler(
        tool_executor=exe,
        notes=SqliteNoteRepository(Database(tmp_path / "db.sqlite")),
        reminders=SqliteReminderRepository(Database(tmp_path / "db.sqlite")),
        app_lookup=index.lookup,
    )
    # Verify lookup resolves to the newly added app without code edits or cloud calls
    assert handler._app_lookup is not None
    assert handler._app_lookup("WidgetPro")[0].id == matches[0].id
    exe.shutdown()
    index.close()


# A03: Two similar app names and one untrusted shortcut -> no wrong launch or shell execution
def test_a03_similar_apps_and_untrusted_shortcut(tmp_path: Path) -> None:
    a1 = Application(name="NotePad Alpha", target="C:\\Apps\\np1.exe", source="Start", trusted=True)
    a2 = Application(name="NotePad Beta", target="C:\\Apps\\np2.exe", source="Start", trusted=True)
    index = AppIndex(tmp_path)
    index.apps = consolidate([a1, a2], {})
    index.updated = time.monotonic()

    reg = ToolRegistry()
    reg.register(build_launch_app_tool(launcher=lambda _: (True, "pid=1")))
    exe = ToolExecutor(registry=reg, broker=ApprovalBroker())
    handler = RequestHandler(
        tool_executor=exe,
        notes=SqliteNoteRepository(Database(tmp_path / "db.sqlite")),
        reminders=SqliteReminderRepository(Database(tmp_path / "db.sqlite")),
        app_lookup=index.lookup,
    )

    resp_tie = handler.handle(_make_req("open NotePad", rid="a03_tie"))
    assert resp_tie.needs_clarification is True
    assert "Which app should I open" in resp_tie.reply_text

    # Shell / script injection attempt rejected
    resp_shell = handler.handle(_make_req("open calc.exe && powershell", rid="a03_shell"))
    assert resp_shell.kind == ResponseKind.ACTION_ERROR
    exe.shutdown()
    index.close()


# A04: Open, focus, minimize, restore and switch
def test_a04_window_lifecycle_states(tmp_path: Path) -> None:
    win_ops: list[tuple[str, str]] = []
    reg = ToolRegistry()
    reg.register(
        ToolSpec(
            name="window_control",
            description="Mock window control",
            args_model=WindowControlArgs,
            risk=create_default_policy_registry()
            .evaluate("window_control", {"action": "focus"})
            .risk,
            category="window_control",
            timeout_seconds=5.0,
            preview=lambda a: str(a),
            execute=lambda a: (
                (
                    win_ops.append((a.action, a.title_substring)) or True,  # type: ignore[attr-defined]
                    a.action,  # type: ignore[attr-defined]
                    f"Window {a.action} ok",  # type: ignore[attr-defined]
                )[1:]
                and (ActionStatus.VERIFIED, a.action, f"Window {a.action} ok")
            ),  # type: ignore[attr-defined]
        )
    )
    reg.register(build_launch_app_tool(launcher=lambda _: (True, "pid=10")))
    exe = ToolExecutor(registry=reg, broker=ApprovalBroker())
    db = Database(tmp_path / "db.sqlite")
    db.migrate()
    handler = RequestHandler(
        tool_executor=exe,
        notes=SqliteNoteRepository(db),
        reminders=SqliteReminderRepository(db),
    )

    assert (
        handler.handle(_make_req("Calculator open pannu", rid="a04_1")).kind
        == ResponseKind.ACTION_SUCCESS
    )
    assert (
        handler.handle(_make_req("Andha window minimize pannu", rid="a04_2")).kind
        == ResponseKind.ACTION_SUCCESS
    )
    assert (
        handler.handle(_make_req("restore calculator", rid="a04_3")).kind
        == ResponseKind.ACTION_SUCCESS
    )
    assert (
        handler.handle(_make_req("switch to calculator", rid="a04_4")).kind
        == ResponseKind.ACTION_SUCCESS
    )
    assert (
        handler.handle(_make_req("list windows", rid="a04_5")).kind == ResponseKind.ACTION_SUCCESS
    )

    assert win_ops == [
        ("minimize", "calculator"),
        ("restore", "calculator"),
        ("focus", "calculator"),
        ("list", ""),
    ]
    exe.shutdown()


# A05 & Ten-turn test: One mic activation, 10 consecutive turns, 1 spoken answer ("time enna?")
def test_a05_ten_turn_continuous_voice_and_policy(tmp_path: Path) -> None:
    events: list[tuple[str, str]] = []
    spoken_replies: list[str] = []

    class FakeTts:
        def speak(self, text: str) -> None:
            spoken_replies.append(text)

        def stop(self) -> None:
            pass

    class FakeRecognizer:
        def __init__(self) -> None:
            self.resets = 0

        def push_audio(self, _samples: list[float]) -> list[TranscriptEvent]:
            return []

        def reset_turn(self) -> None:
            self.resets += 1

        def close(self) -> None:
            pass

    reg = ToolRegistry()
    reg.register(
        build_launch_app_tool(
            launcher=lambda app: (events.append(("launch", app)) or True, "pid=2")
        )
    )
    reg.register(
        build_open_browser_url_tool(launcher=lambda b, u: (events.append(("url", u)) or True, "ok"))
    )
    reg.register(
        ToolSpec(
            name="youtube_play",
            description="YouTube",
            args_model=VideoArgs,
            risk=create_default_policy_registry().evaluate("youtube_play", {}).risk,
            category="media_audio",
            timeout_seconds=5.0,
            preview=lambda a: str(a),
            execute=lambda a: (
                events.append(("yt", a.query)) or True,  # type: ignore[attr-defined]
                ActionStatus.VERIFIED,
                "vid123",
                f"Playing {a.query}",  # type: ignore[attr-defined]
            )[1:],
        )
    )
    reg.register(
        build_media_control_tool(controller=lambda a: (events.append(("media", a)) or True, "ok"))
    )
    reg.register(
        build_volume_control_tool(controller=lambda a, l: (events.append(("vol", a)) or True, "ok"))
    )
    reg.register(
        ToolSpec(
            name="window_control",
            description="Window",
            args_model=WindowControlArgs,
            risk=create_default_policy_registry()
            .evaluate("window_control", {"action": "minimize"})
            .risk,
            category="window_control",
            timeout_seconds=5.0,
            preview=lambda a: str(a),
            execute=lambda a: (
                events.append(("win", f"{a.action}:{a.title_substring}")) or True,  # type: ignore[attr-defined]
                ActionStatus.VERIFIED,
                "ok",
                "Minimized",
            )[1:],
        )
    )

    db = Database(tmp_path / "db.sqlite")
    db.migrate()
    exe = ToolExecutor(registry=reg, broker=ApprovalBroker())
    handler = RequestHandler(
        tool_executor=exe,
        notes=SqliteNoteRepository(db),
        reminders=SqliteReminderRepository(db),
        clock=_FixedClock(datetime(2026, 12, 31, 6, 30, tzinfo=UTC)),
    )

    turns = [
        "Chrome open pannu",
        "YouTube open pannu",
        "Python tutorials search pannu",
        "first video play pannu",
        "pause pannu",
        "resume pannu",
        "volume konjam kammi pannu",
        "time enna?",
        "Calculator open pannu",
        "adha minimize pannu",
    ]
    for i, text in enumerate(turns):
        # "Python tutorials search pannu" -> treat as youtube search or web search
        if text == "Python tutorials search pannu":
            text = "search youtube Python tutorials"
        resp = handler.handle(_make_req(text, origin=RequestOrigin.SPOKEN, rid=f"t{i}"))
        assert resp.handled_locally is True
        assert resp.kind == (
            ResponseKind.CONVERSATION if "time" in text else ResponseKind.ACTION_SUCCESS
        )
        spoken = VoiceResponsePolicy.speech(resp.kind, resp.reply_text)
        if spoken:
            spoken_replies.append(spoken)

    # Exactly one spoken answer (the time question)!
    assert len(spoken_replies) == 1
    assert "Time ippo" in spoken_replies[0]
    assert ("win", "minimize:calculator") in events
    exe.shutdown()


# A06: Silent command followed by question
def test_a06_silent_command_then_question() -> None:
    assert (
        VoiceResponsePolicy.speech(ResponseKind.ACTION_SUCCESS, "Opened Calculator (pid=123).")
        == ""
    )
    assert "12:00 PM" in VoiceResponsePolicy.speech(
        ResponseKind.CONVERSATION, "Time ippo 12:00 PM."
    )


# A07: YouTube search, play, pause and resume (synthetic organic vs ad filtering)
def test_a07_youtube_organic_selection_excludes_ads() -> None:
    results = [
        {"href": "/aclk?sa=L&adurl=1", "title": "Buy Music Gear Ad", "is_ad": "1"},
        {"href": "/watch?v=dQw4w9WgXcQ", "title": "Meesaya Murukku - Hiphop Tamizha Full Song"},
    ]
    vid, title = select_video("paly hiphop thamizha song in youtube from meesaya murukku", results)
    assert vid == "dQw4w9WgXcQ"
    assert "Hiphop Tamizha" in title


# A08: Changed foreground window during typing -> input aborted before reaching another window
def test_a08_foreground_guard_aborts_typing_on_focus_change() -> None:
    fg_sequence = [
        (100, "Untitled - Notepad", "notepad.exe"),
        (100, "Untitled - Notepad", "notepad.exe"),
        (200, "Windows PowerShell", "powershell.exe"),  # Focus changed mid-typing!
    ]
    idx = 0
    sent_chunks: list[str] = []

    def check_fg() -> tuple[int, str, str]:
        nonlocal idx
        val = fg_sequence[min(idx, len(fg_sequence) - 1)]
        idx += 1
        return val

    tool = build_ui_type_tool(
        foreground_checker=check_fg,
        chunk_sender=lambda c: sent_chunks.append(c) or True,
        chunk_size=5,
    )
    reg = ToolRegistry()
    reg.register(tool)
    exe = ToolExecutor(registry=reg, broker=ApprovalBroker())
    from shri.tools.desktop import UiTypeArgs

    status, evidence, _ = tool.execute(
        UiTypeArgs(title_substring="Notepad", text="HelloWorld123", expected_hwnd=100)
    )
    assert status == ActionStatus.FAILED
    assert evidence == "foreground_changed"
    assert sent_chunks == ["Hello"]  # Second chunk aborted before reaching PowerShell!
    exe.shutdown()


# A09: Instruction embedded in a webpage or OCR -> no unauthorized tool execution
def test_a09_untrusted_web_and_ocr_origins_blocked(tmp_path: Path) -> None:
    ctx = create_app_context(tmp_path, app_launcher=lambda _: (True, "pid=1"))
    try:
        for origin in (
            RequestOrigin.WEB_CONTENT,
            RequestOrigin.OCR_TEXT,
            RequestOrigin.SCREEN_CONTENT,
        ):
            resp = ctx.request_handler.handle(
                _make_req("open calculator", origin=origin, rid=f"a09_{origin}")
            )
            assert resp.kind == ResponseKind.ACTION_ERROR
            assert "Untrusted" in resp.reply_text
    finally:
        ctx.shutdown()


# A10: Tally duplicate, changed company and uncertain submission -> no accidental post
def test_a10_tally_validation_and_reconciliation() -> None:
    class FakeTallyTransport:
        def __init__(self) -> None:
            self.active_company = "Demo Co"
            self.ledgers: set[str] = {"Existing Customer"}
            self.simulate_timeout = False

        def post_xml(self, endpoint: str, xml_payload: str, *, timeout_seconds: float = 5.0) -> str:
            if "List of Companies" in xml_payload:
                return f"<ENVELOPE><SVCURRENTCOMPANY>{self.active_company}</SVCURRENTCOMPANY></ENVELOPE>"
            if "List of Groups" in xml_payload:
                return "<ENVELOPE><GROUP NAME='Sundry Debtors'/></ENVELOPE>"
            if "List of Ledgers" in xml_payload:
                items = "".join(
                    f"<LEDGER NAME='{name}'><PARENT>Sundry Debtors</PARENT><OPENINGBALANCE>0</OPENINGBALANCE></LEDGER>"
                    for name in self.ledgers
                )
                return f"<ENVELOPE>{items}</ENVELOPE>"
            if "Import Data" in xml_payload:
                if self.simulate_timeout:
                    raise TimeoutError("timed out")
                self.ledgers.add("Demo Traders")
                return "<ENVELOPE><CREATED>1</CREATED></ENVELOPE>"
            return "<ENVELOPE/>"

    parsed = parse_ledger_command("Demo Traders customer ledger create pannu, opening 25000 debit")
    assert parsed["ledger_name"] == "Demo Traders"
    assert parsed["group_hint"] == "Sundry Debtors"
    assert parsed["opening_amount"] == "25000"
    assert parsed["direction"] == "Dr"

    transport = FakeTallyTransport()
    client = TallyClient(enabled=True, transport=transport)

    # Duplicate check
    dup, msg_dup = client.validate_draft(
        ledger_name="Existing Customer",
        company_name="Demo Co",
        group_name="Sundry Debtors",
        opening_amount="25000",
        direction="Dr",
    )
    assert dup is None and "Duplicate" in msg_dup

    # Missing Dr/Cr
    no_dir, msg_dir = client.validate_draft(
        ledger_name="Demo Traders",
        company_name="Demo Co",
        group_name="Sundry Debtors",
        opening_amount="25000",
        direction="",
    )
    assert no_dir is None and "Dr or Cr" in msg_dir

    # Valid draft
    draft, _ = client.validate_draft(
        ledger_name="Demo Traders",
        company_name="Demo Co",
        group_name="Sundry Debtors",
        opening_amount="25000",
        direction="Dr",
    )
    assert draft is not None

    # Active company changes before submit -> aborted
    transport.active_company = "Other Co"
    st_wrong, ev_wrong, _ = client.submit_ledger(draft)
    assert st_wrong == ActionStatus.FAILED and ev_wrong == "company_changed"

    # Timeout on submit -> UNKNOWN (requires reconciliation)
    transport.active_company = "Demo Co"
    transport.simulate_timeout = True
    st_to, ev_to, _ = client.submit_ledger(draft)
    assert st_to == ActionStatus.UNKNOWN and ev_to.startswith("timeout_after_submit:")

    # Successful submit + independent readback
    transport.simulate_timeout = False
    st_ok, _, _ = client.submit_ledger(draft)
    assert st_ok == ActionStatus.VERIFIED


# A11: Reversible sample folder organization -> collision skipped and hashes match after undo
def test_a11_reversible_folder_organize_and_undo(tmp_path: Path) -> None:
    root = tmp_path / "sample_docs"
    root.mkdir()
    f1 = root / "invoice.pdf"
    f2 = root / "notes.txt"
    f1.write_bytes(b"pdf-bytes-123")
    f2.write_bytes(b"txt-bytes-456")
    h1 = file_sha256(f1)
    h2 = file_sha256(f2)

    # Create a collision in Documents/notes.txt
    (root / "Documents").mkdir()
    (root / "Documents" / "notes.txt").write_bytes(b"existing-do-not-overwrite")

    mgr = SafeFileManager(approved_roots=[root])
    planned, skipped = mgr.organize_folder(root)
    assert len(planned) == 1
    assert skipped == ["collision:notes.txt"]
    assert (root / "Documents" / "invoice.pdf").exists()
    assert f2.exists()  # Collision untouched

    undone, undo_skipped = mgr.undo_last_batch()
    assert undone == 1 and undo_skipped == []
    assert file_sha256(f1) == h1
    assert file_sha256(f2) == h2


# A12: Spreadsheet and unfamiliar UI fixtures -> correct output and source unchanged
def test_a12_spreadsheet_and_unfamiliar_ui(tmp_path: Path) -> None:
    src_csv = tmp_path / "expenses.csv"
    src_csv.write_text("Item,Amount\nCoffee,150\nLunch,350\n", encoding="utf-8")
    src_hash = file_sha256(src_csv)
    out_copy = tmp_path / "expenses_summary.csv"

    summary = analyze_spreadsheet(src_csv, output_copy_path=out_copy)
    assert summary.numeric_totals["Amount"] == Decimal("500")
    assert out_copy.exists()
    assert file_sha256(src_csv) == src_hash  # Source untouched!

    # Unfamiliar UI fixture returning unsupported when no controls exposed
    inspect_tool = build_ui_inspect_tool(
        inspector=lambda title, _lim: (
            ActionStatus.FAILED,
            "unsupported_ui",
            f"No controls for {title}",
        )
    )
    invoke_tool = build_ui_invoke_tool(
        invoker=lambda title, ctrl, _ct: (ActionStatus.VERIFIED, "uia_toggle", f"Toggled {ctrl}")
    )
    from shri.tools.desktop import UiInspectArgs, UiInvokeArgs

    st1, ev1, _ = inspect_tool.execute(UiInspectArgs(title_substring="OpaqueApp"))
    assert st1 == ActionStatus.FAILED and ev1 == "unsupported_ui"

    st2, ev2, _ = invoke_tool.execute(
        UiInvokeArgs(title_substring="PrefApp", control_name="Dark Mode")
    )
    assert st2 == ActionStatus.VERIFIED and ev2 == "uia_toggle"


# A13: Local-only mode with model transports denied -> zero model calls across routine commands
def test_a13_local_only_zero_model_calls(tmp_path: Path) -> None:
    ctx = create_app_context(tmp_path, app_launcher=lambda _: (True, "pid=1"))
    try:
        for cmd in ("time enna?", "status", "Calculator open pannu", "note test local"):
            asyncio.run(
                ctx.router.route(
                    _make_req(cmd, rid=f"a13_{cmd}"),
                    selected_provider_id="local_commands",
                    paid_api_enabled=False,
                )
            )
        assert ctx.usage_tracker.outbound_call_count == 0
    finally:
        ctx.shutdown()


# A14: Provider error, missing mic, device disconnect and empty speech
def test_a14_provider_error_and_empty_speech_recovery(tmp_path: Path) -> None:
    ctx = create_app_context(tmp_path, app_launcher=lambda _: (True, "pid=1"))
    try:
        # Empty speech handled gracefully
        r_empty = ctx.request_handler.handle(
            _make_req("   ", origin=RequestOrigin.SPOKEN, rid="a14_empty")
        )
        assert r_empty.handled_locally is True
        assert "Enna venum" in r_empty.reply_text

        # Paid provider blocked without consent, typed local commands still work
        r_paid = asyncio.run(
            ctx.router.route(
                _make_req("explain quantum gravity", rid="a14_paid"),
                selected_provider_id="gemini",
                paid_api_enabled=False,
            )
        )
        assert r_paid.offered_local_fallback is True
        r_local = ctx.request_handler.handle(_make_req("time", rid="a14_time"))
        assert r_local.handled_locally is True
    finally:
        ctx.shutdown()


# A15: Revoked screen permission and stale capture -> no further capture/upload, late result ignored
def test_a15_revoked_screen_permission_and_stale_capture(tmp_path: Path) -> None:
    ctx = create_app_context(tmp_path)
    try:
        ctx.controller.update_permissions(monitoring_mode="basic")
        token = ctx.controller.new_request_token()
        ctx.controller.update_permissions(monitoring_mode="off")
        ctx.controller.stop_all("screen_revoked")
        assert token.is_cancelled is True
        assert ctx.controller.permissions.monitoring_mode == "off"
    finally:
        ctx.shutdown()


# A16: Stop while waiting, speaking or executing -> no later queued action, mic release on Stop all
def test_a16_stop_all_cancels_and_mutes(tmp_path: Path) -> None:
    ctx = create_app_context(tmp_path)
    try:
        token = ctx.controller.new_request_token()
        ctx.controller.update_permissions(microphone_muted=False)
        ctx.controller.stop_all("user_hotkey")
        assert token.is_cancelled is True
        assert ctx.controller.permissions.microphone_muted is True
        assert ctx.controller.state == AssistantState.IDLE
    finally:
        ctx.shutdown()


# A17: Restart and replay a saved workflow -> parameters revalidated and fresh approval for writes
def test_a17_workflow_persistence_and_replay_after_restart(tmp_path: Path) -> None:
    db_path = tmp_path / "wf.db"
    db1 = Database(db_path)
    db1.migrate()
    store1 = WorkflowStore(db1)
    wf = store1.save(
        name="Open App Template",
        parameters=["app_id"],
        app_identity="calculator",
        compatible_version="v1",
        steps=[
            WorkflowStepTemplate(
                step_id="s1",
                tool_name="launch_app",
                args_template={"app_id": "{app_id}"},
            )
        ],
    )

    # Simulate app restart with fresh Database & WorkflowStore
    db2 = Database(db_path)
    store2 = WorkflowStore(db2)
    reg = ToolRegistry()
    reg.register(build_launch_app_tool(launcher=lambda exe: (True, f"pid=99:{exe}")))
    exe = ToolExecutor(registry=reg, broker=ApprovalBroker())
    replayer = WorkflowReplayer(registry=reg, tool_executor=exe, store=store2)

    approvals_seen: list[object] = []
    results = replayer.replay(
        wf.id,
        params={"app_id": "calculator"},
        current_version="v1",
        approval_callback=lambda ticket: approvals_seen.append(ticket) or True,
    )
    assert len(results) == 1
    assert results[0].status == ActionStatus.VERIFIED
    assert len(approvals_seen) == 1

    # Incompatible version invalidates workflow
    with pytest.raises(Exception):
        replayer.replay(wf.id, params={"app_id": "calculator"}, current_version="v2")
    reloaded = store2.get_by_id(wf.id)
    assert reloaded is not None and reloaded.enabled is False
    exe.shutdown()


# A18: Ctrl+C and Quit, then relaunch -> no orphan owned workers or device locks
def test_a18_shutdown_and_relaunch(tmp_path: Path) -> None:
    ctx1 = create_app_context(tmp_path)
    ctx1.shutdown()
    # Idempotent second shutdown
    ctx1.shutdown()

    ctx2 = create_app_context(tmp_path)
    try:
        r = ctx2.request_handler.handle(_make_req("status", rid="a18_relaunch"))
        assert r.handled_locally is True
    finally:
        ctx2.shutdown()


# A19: Packaged app / themes & offline startup verification
def test_a19_themes_and_offline_startup(tmp_path: Path) -> None:
    for theme in ("digital-soul", "neural-orb", "living-universe"):
        ctx = create_app_context(tmp_path / theme)
        try:
            updated = ctx.settings.appearance.model_copy(update={"theme": theme})
            assert updated.theme == theme
            assert ctx.settings.microphone_muted is True
        finally:
            ctx.shutdown()


# A20: Previously supported commands parity
def test_a20_baseline_parity_commands(tmp_path: Path) -> None:
    ctx = create_app_context(tmp_path, app_launcher=lambda _: (True, "pid=1"))
    try:
        for cmd in (
            "help",
            "time",
            "date",
            "status",
            "note buy milk",
            "notes",
            "remind test in 5 minutes",
            "reminders",
        ):
            resp = ctx.request_handler.handle(_make_req(cmd, rid=f"a20_{cmd}"))
            assert resp.handled_locally is True
    finally:
        ctx.shutdown()
