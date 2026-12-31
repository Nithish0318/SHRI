"""Local discovery, permission boundaries and desktop command routing."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from shri.bootstrap import create_app_context
from shri.core.apps import Application, launch_query, match_apps
from shri.core.errors import ShriError
from shri.core.models import ActionStatus, RequestOrigin, UserRequest
from shri.core.response import ResponseKind
from shri.tools.app_discovery import executable
from shri.tools.app_index import AppIndex, consolidate
from shri.voice.response_policy import VoiceResponsePolicy


def app(name: str, filename: str, trusted: bool = True) -> Application:
    return Application(
        name, "C:\\Programs\\" + filename + ".exe", "Shortcut", aliases=(filename,), trusted=trusted
    )


def test_names_and_spoken_variants() -> None:
    rows = [
        app("LedgerPrime", "ledger"),
        app("Microsoft Excel", "Excel"),
        app("Adobe Photoshop", "photoshop"),
        app("Visual Studio Code", "Code"),
        app("Antigravity", "Antigravity"),
    ]
    catalog = list(consolidate(rows + rows, {}).values())
    assert len(catalog) == 5
    for query, index in [
        ("Ledger", 0),
        ("LEdger prime", 0),
        ("ledger prme", 0),
        ("ex cel", 1),
        ("photo shop", 2),
        ("vs code", 3),
        ("anti gravity", 4),
    ]:
        assert match_apps(query, catalog) == [catalog[index]]
    assert match_apps("Photoshop", [app("Photos", "Photos")]) == []
    for text in ("Open Ledger", "Ledger open pannu", "Ledger திற", "Please launch Ledger."):
        assert launch_query(text) == "Ledger"


def test_choices_and_broker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = create_app_context(tmp_path)
    called = []

    def fake_launch(row):
        called.append(row.name)
        return ActionStatus.VERIFIED, "verified", "Opened " + row.name

    monkeypatch.setattr("shri.tools.windows.launch", fake_launch)
    rows = [
        app("Orbit Writer", "Writer"),
        app("Orbit Reader", "Reader"),
        app("Portable Reader", "Portable", False),
    ]
    ctx.app_index.apps = consolidate(rows, {})
    ctx.app_index.updated = time.monotonic()
    prompts = []

    def run(text, ident):
        return ctx.request_handler.handle(
            UserRequest(ident, RequestOrigin.SPOKEN, text),
            approval_callback=lambda ticket: prompts.append(ticket.tool_id) or False,
        )

    try:
        assert run("Orbit open pannu", "a").needs_clarification
        assert not called
        assert run("two", "b").kind == ResponseKind.ACTION_SUCCESS
        assert called == ["Orbit Writer"] and not prompts
        resp = run("open Writer", "c")
        assert VoiceResponsePolicy.speech(resp.kind, resp.reply_text) == ""
        run("open Writer", "c")
        assert called == ["Orbit Writer"] * 2
        assert run("open portable", "d").kind == ResponseKind.ACTION_ERROR
        assert prompts == ["launch_app"]
        assert "Application Manager" in run("open unlisted", "e").reply_text
        assert not run("open Writer", "f").needs_clarification
        for payload in (
            {"app_id": "cmd.exe"},
            {"app_id": "C:\\Temp\\foo.exe"},
            {"app_id": "chrome", "args": "--debug"},
        ):
            with pytest.raises(ShriError):
                ctx.tool_registry.validate_args("launch_app", payload)
        assert run("open powershell.exe", "g").kind == ResponseKind.ACTION_ERROR
        assert len(called) == 3
    finally:
        ctx.shutdown()


def test_refresh_custom_folder_alias_and_removal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "Star.exe"
    target.write_bytes(b"test data only")

    def discover(folders, custom):
        if str(target) in custom or str(tmp_path) in folders:
            yield Application("Star", str(target), "Custom", custom=bool(custom))

    monkeypatch.setattr("shri.tools.app_index.discover", discover)
    monkeypatch.setattr("shri.tools.app_index.executable", lambda name: Path(name))
    monkeypatch.setattr("shri.tools.app_index.local_path", lambda name: Path(name))
    index = AppIndex(tmp_path)
    try:
        index.change("add", str(target))
        row = index.lookup("Star")[0]
        assert row.custom
        index.change("aliases", row.id, "Nebula, cosmic")
        assert index.lookup("Nebula")[0].id == row.id
        assert json.loads(index.path.read_text(encoding="utf8"))[0]["target"] == str(target)
        assert AppIndex(tmp_path).aliases[row.id] == ["Nebula", "cosmic"]
        index.change("remove", str(target))
        assert not index.lookup("Star") and target.exists()
        index.change("folder", str(tmp_path))
        assert index.lookup("Star")
        index.change("forget", str(tmp_path))
        assert not index.lookup("Star")
    finally:
        index.close()


@pytest.mark.parametrize(
    "raw", [r"\\server\share\run.exe", "cmd.exe /c calc", "https://example.org", "file.bat"]
)
def test_executable_rejects_commands(raw: str) -> None:
    assert executable(raw) is None


def test_spoken_verb_joined_to_app_name(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from shri.voice.tinyasr import TranscriptEvent, TranscriptKind

    ctx = create_app_context(tmp_path)
    row = app("LedgerPrime", "ledger")
    ctx.app_index.apps = {row.id: row}
    ctx.app_index.updated = time.monotonic()
    prompted = []

    def launch_match(chosen):
        prompted.append(chosen.id)
        return ActionStatus.VERIFIED, "foreground", "Focused app"

    monkeypatch.setattr("shri.tools.windows.launch", launch_match)
    try:
        resp = ctx.voice_service.pipeline.handle_transcript(
            TranscriptEvent(TranscriptKind.END_OF_TURN, "OpenLedgr Prime.", "English")
        )
        assert resp and resp.kind == ResponseKind.ACTION_SUCCESS
        assert prompted == [row.id]
    finally:
        ctx.shutdown()
