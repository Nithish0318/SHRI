"""Local environment diagnostics for SHRI (no network probes, no secrets)."""

from __future__ import annotations

import importlib.util
import platform
import sys
from dataclasses import dataclass
from pathlib import Path

from shri.config.settings import SettingsStore, get_runtime_data_dir
from shri.memory.database import Database
from shri.security.credentials import CredentialVault


@dataclass(frozen=True, slots=True)
class DiagnosticCheck:
    """Single non-sensitive environment check result."""

    name: str
    status: str  # "ok" | "warn" | "fail"
    detail: str


def _module_available(module_name: str) -> bool:
    try:
        return importlib.util.find_spec(module_name) is not None
    except (ModuleNotFoundError, ValueError):
        return False


def run_diagnostics(
    runtime_dir: Path | None = None,
    vault: CredentialVault | None = None,
) -> list[DiagnosticCheck]:
    """Run local diagnostics without making network calls or exposing secrets."""
    checks: list[DiagnosticCheck] = []
    target_dir = runtime_dir or get_runtime_data_dir()

    # 1. OS and Python
    arch = platform.architecture()[0]
    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    os_name = f"{platform.system()} {platform.release()}"
    py_ok = sys.version_info >= (3, 11) and arch == "64bit"
    checks.append(
        DiagnosticCheck(
            name="python_runtime",
            status="ok" if py_ok else "warn",
            detail=f"{os_name}, Python {py_ver} ({arch})",
        )
    )

    # 2. Writable runtime directory
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
        probe = target_dir / ".write_probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        checks.append(DiagnosticCheck(name="runtime_dir", status="ok", detail=str(target_dir)))
    except OSError as exc:
        checks.append(
            DiagnosticCheck(
                name="runtime_dir",
                status="fail",
                detail=f"Not writable ({type(exc).__name__})",
            )
        )

    # 3. Settings validation
    try:
        store = SettingsStore(target_dir / "settings.json")
        settings = store.load()
        checks.append(
            DiagnosticCheck(
                name="settings",
                status="ok",
                detail=(
                    f"provider={settings.provider}, "
                    f"monitoring={settings.monitoring_mode}, "
                    f"mic_muted={settings.microphone_muted}"
                ),
            )
        )
    except Exception as exc:
        checks.append(
            DiagnosticCheck(
                name="settings",
                status="fail",
                detail=f"Invalid settings ({type(exc).__name__})",
            )
        )

    # 4. SQLite database & migrations
    try:
        db = Database(target_dir / "shri.db")
        version = db.migrate()
        checks.append(
            DiagnosticCheck(
                name="database",
                status="ok",
                detail=f"SQLite schema v{version} at {db.path.name}",
            )
        )
    except Exception as exc:
        checks.append(
            DiagnosticCheck(
                name="database",
                status="fail",
                detail=f"Database error ({type(exc).__name__})",
            )
        )

    # 5. Credential vault backend
    cred_vault = vault or CredentialVault()
    vault_ok, backend_name = cred_vault.backend_info()
    checks.append(
        DiagnosticCheck(
            name="credential_vault",
            status="ok" if vault_ok else "warn",
            detail=f"backend={backend_name}",
        )
    )

    # 6. Audio devices (optional, local only)
    if _module_available("sounddevice"):
        try:
            import sounddevice as sd

            devices = sd.query_devices()
            input_count = sum(1 for d in devices if d.get("max_input_channels", 0) > 0)
            checks.append(
                DiagnosticCheck(
                    name="audio_devices",
                    status="ok" if input_count > 0 else "warn",
                    detail=f"sounddevice available, input_devices={input_count}",
                )
            )
        except Exception as exc:
            checks.append(
                DiagnosticCheck(
                    name="audio_devices",
                    status="warn",
                    detail=f"Audio query unavailable ({type(exc).__name__})",
                )
            )
    else:
        checks.append(
            DiagnosticCheck(
                name="audio_devices",
                status="warn",
                detail="sounddevice not installed (typed input/output remains available)",
            )
        )

    # 7. TinyASR & openWakeWord local voice readiness
    from shri.voice.tinyasr import TinyAsrRecognizer
    from shri.voice.wake import OpenWakeWordDetector

    asr_ok, asr_detail = TinyAsrRecognizer().is_available()
    checks.append(
        DiagnosticCheck(
            name="tinyasr",
            status="ok" if asr_ok else "warn",
            detail=asr_detail,
        )
    )
    wake_ok, wake_detail = OpenWakeWordDetector().is_available()
    checks.append(
        DiagnosticCheck(
            name="openwakeword",
            status="ok" if wake_ok else "warn",
            detail=wake_detail,
        )
    )

    # 8. Optional feature modules (no network probes)
    optional_groups = {
        "ui_pyside6": "PySide6",
        "monitoring_mss": "mss",
        "monitoring_cv2": "cv2",
        "provider_gemini": "google.genai",
        "provider_openai": "openai",
        "automation_pywinauto": "pywinauto",
        "automation_playwright": "playwright",
        "scheduler_apscheduler": "apscheduler",
    }
    available = [k for k, mod in optional_groups.items() if _module_available(mod)]
    missing = [k for k, mod in optional_groups.items() if not _module_available(mod)]
    checks.append(
        DiagnosticCheck(
            name="optional_modules",
            status="ok" if not missing else "warn",
            detail=f"installed={len(available)}, missing={','.join(missing) or 'none'}",
        )
    )

    return checks


def main() -> int:
    """CLI entrypoint for `python -m shri.doctor`."""
    checks = run_diagnostics()
    has_failure = False
    for check in checks:
        tag = check.status.upper()
        print(f"[{tag}] {check.name}: {check.detail}")
        if check.status == "fail":
            has_failure = True
    return 1 if has_failure else 0


if __name__ == "__main__":
    raise SystemExit(main())
