"""Phase 16 integration & regression tests: replay, offline, mic, OAuth, migration."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from shri.bootstrap import create_app_context
from shri.core.cancellation import CancellationToken
from shri.core.errors import ShriError
from shri.memory.database import Database
from shri.providers.chatgpt_plan import ChatGptPlanProvider
from shri.security.approvals import ApprovalBroker
from shri.voice.devices import list_audio_devices


def test_permission_ticket_replay_is_rejected() -> None:
    broker = ApprovalBroker()
    ticket = broker.create_ticket(
        request_id="r1",
        tool_id="launch_app",
        source="typed",
        target="desktop",
        arguments={"app_id": "calculator"},
        preview_text="Open Calculator",
    )
    ok1, _ = broker.consume_approval(
        ticket.approval_id,
        current_target="desktop",
        tool_id="launch_app",
        arguments={"app_id": "calculator"},
        cancellation=CancellationToken(),
    )
    assert ok1 is True

    # Replay of the exact same ticket must fail
    ok2, reason2 = broker.consume_approval(
        ticket.approval_id,
        current_target="desktop",
        tool_id="launch_app",
        arguments={"app_id": "calculator"},
        cancellation=CancellationToken(),
    )
    assert ok2 is False
    assert "already used" in reason2.lower() or "not found" in reason2.lower()


def test_unavailable_mic_and_malformed_tool_args(tmp_runtime_dir: Path) -> None:
    # Audio enumeration never crashes even without sounddevice
    devices = list_audio_devices()
    assert isinstance(devices, list)

    ctx = create_app_context(tmp_runtime_dir)
    try:
        with pytest.raises(ShriError):
            ctx.tool_registry.validate_args("launch_app", {"app_id": "powershell.exe"})
        with pytest.raises(ShriError):
            ctx.tool_registry.validate_args("launch_app", {"app_id": "calculator", "cmd": "whoami"})
    finally:
        ctx.shutdown()


async def test_revoked_oauth_and_v1_to_v2_migration_preserves_data(
    tmp_runtime_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Simulate v1 database with an existing note, then run v2 migration
    db_path = tmp_runtime_dir / "legacy.db"
    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, name TEXT, applied_at TEXT);
        INSERT INTO schema_migrations VALUES (1, '0001_initial', '2026-01-01T00:00:00+00:00');
        CREATE TABLE notes (
            id TEXT PRIMARY KEY, title TEXT, body TEXT, created_at TEXT, updated_at TEXT
        );
        INSERT INTO notes VALUES ('n1', 'Legacy', 'Keep me', '2026-01-01', '2026-01-01');
        """
    )
    conn.close()

    db = Database(db_path)
    ver = db.migrate()
    assert ver >= 2

    with db.read_connection() as rconn:
        row = rconn.execute("SELECT body FROM notes WHERE id = 'n1'").fetchone()
        assert row is not None
        assert row["body"] == "Keep me"

    # Revoked OAuth token
    deleted_keys: list[str] = []

    class FakeVault:
        def get_secret(self, _k: str) -> str | None:
            return None

        def delete_secret(self, k: str) -> None:
            deleted_keys.append(k)

    provider = ChatGptPlanProvider(FakeVault(), client_eligible=True)  # type: ignore[arg-type]
    provider.disconnect()
    assert deleted_keys == ["chatgpt_plan_token"]
    ok, reason = await provider.health()
    assert ok is False
    assert reason == "not_signed_in"
