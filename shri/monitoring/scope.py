"""Monitoring modes, bound consent scope, and sensitive-window exclusions."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class MonitoringMode(StrEnum):
    """Explicit screen monitoring modes."""

    OFF = "off"
    BASIC = "basic"
    SMART = "smart"
    INTELLIGENT = "intelligent"


_EXCLUDED_PROCESS_TOKENS: tuple[str, ...] = (
    "1password",
    "bitwarden",
    "keepass",
    "lastpass",
    "dashlane",
    "lockapp",
    "consent.exe",
    "credentialuibroker",
)

_EXCLUDED_TITLE_TOKENS: tuple[str, ...] = (
    "password",
    "sign in",
    "signin",
    "log in",
    "login",
    "bank",
    "incognito",
    "inprivate",
    "private browsing",
    "user account control",
)


@dataclass(frozen=True, slots=True)
class CaptureRegion:
    """Explicitly selected screen region (never whole-desktop fallback)."""

    left: int
    top: int
    width: int
    height: int
    dpi_scale: float = 1.0
    monitor_index: int = 0


@dataclass(frozen=True, slots=True)
class ForegroundSnapshot:
    """Current foreground window identity observed from the OS or fixture."""

    hwnd: int
    process_id: int
    process_name: str
    process_start_time: float
    app_alias: str
    window_title_hint: str = ""
    is_minimized: bool = False
    is_obscured: bool = False
    is_system_locked: bool = False
    is_secure_desktop: bool = False
    is_sleeping: bool = False
    target_exists: bool = True


@dataclass(frozen=True, slots=True)
class MonitoringScope:
    """Consent binding for a single approved window or visible region."""

    session_id: str
    process_id: int
    process_name: str
    process_start_time: float
    hwnd: int
    app_alias: str
    approved_at: datetime
    region: CaptureRegion | None = None


def is_sensitive_target(snapshot: ForegroundSnapshot) -> tuple[bool, str]:
    """Fail-closed check for excluded password, auth, financial, or private windows."""
    proc = snapshot.process_name.lower()
    title = snapshot.window_title_hint.lower()
    if not proc or snapshot.hwnd <= 0 or snapshot.process_id <= 0:
        return True, "unknown_target"
    for token in _EXCLUDED_PROCESS_TOKENS:
        if token in proc:
            return True, f"excluded_process:{token}"
    for token in _EXCLUDED_TITLE_TOKENS:
        if token in title:
            return True, f"excluded_title:{token}"
    return False, "ok"
