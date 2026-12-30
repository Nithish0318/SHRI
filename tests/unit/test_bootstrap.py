"""Phase 01 tests: settings validation, migrations, credential vault, doctor, and smoke."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError
from shri.__main__ import main as cli_main
from shri.bootstrap import create_app_context
from shri.config.settings import Settings, SettingsStore
from shri.doctor import run_diagnostics
from shri.memory.database import Database
from shri.security.credentials import CredentialVault, CredentialVaultError


def test_settings_defaults_and_startup_safety(tmp_runtime_dir: Path) -> None:
    store = SettingsStore(tmp_runtime_dir / "settings.json")
    loaded = store.load()

    assert loaded.owner == "Nithish"
    assert loaded.assistant == "Shri"
    assert loaded.timezone == "Asia/Kolkata"
    assert loaded.language == "Tanglish"
    assert loaded.provider == "local_commands"
    assert loaded.paid_api_enabled is False
    assert loaded.microphone_muted is True
    assert loaded.monitoring_mode == "off"

    # Even if persisted with mic unmuted or monitoring smart, startup safety forces safe defaults.
    unsafe = loaded.model_copy(update={"microphone_muted": False, "monitoring_mode": "smart"})
    store.save(unsafe)
    reloaded = store.load()
    assert reloaded.microphone_muted is True
    assert reloaded.monitoring_mode == "off"


def test_settings_reject_unknown_and_incompatible_fields(tmp_runtime_dir: Path) -> None:
    with pytest.raises(ValidationError):
        Settings.model_validate({"unknown_key": 123})

    with pytest.raises(ValidationError):
        Settings(owner="Nithish", assistant="SHRI", cloud_fallback=True, paid_api_enabled=False)

    with pytest.raises(ValidationError):
        Settings(owner="Nithish", assistant="SHRI", provider="gemini", paid_api_enabled=False)

    with pytest.raises(ValidationError):
        Settings(owner="Nithish", assistant="SHRI", timezone="Invalid/Timezone")

    store = SettingsStore(tmp_runtime_dir / "settings.json")
    store.load()
    reset_settings = store.reset()
    assert reset_settings.provider == "local_commands"


def test_database_migrations_are_idempotent_and_preserve_data(tmp_runtime_dir: Path) -> None:
    db = Database(tmp_runtime_dir / "shri.db")
    v1 = db.migrate()
    assert v1 >= 1

    with db.write_transaction() as conn:
        conn.execute(
            "INSERT INTO notes (id, title, body, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
            ("n1", "Test", "Body", "2026-01-01T00:00:00+00:00", "2026-01-01T00:00:00+00:00"),
        )

    # Running migrations a second time must not fail or lose data.
    v2 = db.migrate()
    assert v2 == v1

    with db.read_connection() as conn:
        row = conn.execute("SELECT title, body FROM notes WHERE id = ?", ("n1",)).fetchone()
        assert row is not None
        assert row["title"] == "Test"
        assert row["body"] == "Body"


def test_credential_vault_rejects_fail_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeFailKeyring:
        pass

    FakeFailKeyring.__module__ = "keyring.backends.fail"
    monkeypatch.setattr("shri.security.credentials.keyring.get_keyring", lambda: FakeFailKeyring())

    vault = CredentialVault()
    ok, name = vault.backend_info()
    assert ok is False
    assert "fail" in name.lower()

    with pytest.raises(CredentialVaultError):
        vault.set_secret("api_key", "secret")


def test_credential_vault_chunks_large_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    store: dict[tuple[str, str], str] = {}

    class FakeWinKeyring:
        pass

    monkeypatch.setattr("shri.security.credentials.keyring.get_keyring", lambda: FakeWinKeyring())

    def fake_set(service: str, key: str, value: str) -> None:
        assert len(value.encode("utf-16-le")) <= 2560
        store[(service, key)] = value

    def fake_get(service: str, key: str) -> str | None:
        return store.get((service, key))

    def fake_del(service: str, key: str) -> None:
        store.pop((service, key), None)

    monkeypatch.setattr("shri.security.credentials.keyring.set_password", fake_set)
    monkeypatch.setattr("shri.security.credentials.keyring.get_password", fake_get)
    monkeypatch.setattr("shri.security.credentials.keyring.delete_password", fake_del)

    vault = CredentialVault()
    large_token = "jwt_" + ("x" * 3500)
    vault.set_secret("chatgpt_plan_token", large_token)
    assert vault.get_secret("chatgpt_plan_token") == large_token
    assert len(store) > 2

    # Overwriting with a short secret cleans up old chunks
    vault.set_secret("chatgpt_plan_token", "short")
    assert vault.get_secret("chatgpt_plan_token") == "short"
    assert len(store) == 1

    vault.delete_secret("chatgpt_plan_token")
    assert vault.get_secret("chatgpt_plan_token") is None
    assert len(store) == 0


def test_doctor_runs_offline_without_failures(tmp_runtime_dir: Path) -> None:
    checks = run_diagnostics(runtime_dir=tmp_runtime_dir)
    by_name = {c.name: c for c in checks}
    assert by_name["runtime_dir"].status == "ok"
    assert by_name["settings"].status == "ok"
    assert by_name["database"].status == "ok"
    assert all(c.status != "fail" for c in checks)


def test_bootstrap_and_cli_smoke(tmp_runtime_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_runtime_dir))
    ctx = create_app_context()
    try:
        assert (ctx.runtime_dir / "settings.json").exists()
        assert (ctx.runtime_dir / "shri.db").exists()
        assert (
            json.loads((ctx.runtime_dir / "settings.json").read_text(encoding="utf-8"))["owner"]
            == "Nithish"
        )
    finally:
        ctx.shutdown()

    exit_code = cli_main(["--smoke"])
    assert exit_code == 0
