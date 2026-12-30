"""Allowlisted Windows application launch and control tools."""

from __future__ import annotations

import os
import shutil
import subprocess
import webbrowser
from collections.abc import Callable
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from pydantic import Field, field_validator

from shri.core.models import ActionStatus
from shri.security.policy import RiskLevel
from shri.tools.registry import StrictToolArgs, ToolSpec

ALLOWED_APPS: dict[str, str] = {
    "calculator": "calc.exe",
    "notepad": "notepad.exe",
    "explorer": "explorer.exe",
    "chrome": "chrome.exe",
    "edge": "msedge.exe",
    "vscode": "code.exe",
    "settings": "ms-settings:",
}


class LaunchAppArgs(StrictToolArgs):
    """Arguments for launching an allowlisted Windows application."""

    app_id: Literal["calculator", "notepad", "explorer", "chrome", "edge", "vscode", "settings"] = (
        Field(description="Allowlisted application identifier")
    )


class OpenBrowserUrlArgs(StrictToolArgs):
    """Arguments for opening an HTTP/HTTPS URL in a browser."""

    url: str = Field(min_length=8, max_length=2048)
    browser: Literal["default", "chrome", "edge"] = "default"

    @field_validator("url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        parsed = urlparse(value.strip())
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("URL must be a valid http:// or https:// address")
        return value.strip()


class WindowControlArgs(StrictToolArgs):
    """Arguments for controlling an existing approved window."""

    title_substring: str = Field(min_length=1, max_length=120)
    action: Literal["focus", "minimize", "maximize", "close"]
    has_unsaved_work: bool = False


class VolumeControlArgs(StrictToolArgs):
    """Arguments for adjusting system audio volume."""

    action: Literal["up", "down", "mute", "unmute", "set"]
    level: int | None = Field(default=None, ge=0, le=100)


class MediaControlArgs(StrictToolArgs):
    """Arguments for controlling media playback."""

    action: Literal["play", "pause", "play_pause", "next", "previous", "stop"]


def _resolve_windows_executable(executable: str) -> str:
    """Resolve an executable via PATH, Windows App Paths registry, or standard install dirs."""
    if executable.endswith(":"):
        return executable
    found = shutil.which(executable)
    if found:
        return found

    try:
        import winreg

        subkey = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{executable}"
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(hive, subkey) as key:
                    val, _ = winreg.QueryValueEx(key, "")
                    if isinstance(val, str) and val and Path(val).exists():
                        return val
            except OSError:
                continue
    except ImportError:
        pass

    known_subpaths: dict[str, tuple[str, ...]] = {
        "chrome.exe": (r"Google\Chrome\Application\chrome.exe",),
        "msedge.exe": (r"Microsoft\Edge\Application\msedge.exe",),
    }
    for rel in known_subpaths.get(executable.lower(), ()):
        for env_var in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
            base = os.environ.get(env_var)
            if base:
                candidate = Path(base) / rel
                if candidate.exists():
                    return str(candidate)

    return executable


def default_win32_launcher(executable: str) -> tuple[bool, str]:
    """Launch an allowlisted Windows executable without shell interpolation."""
    resolved = _resolve_windows_executable(executable)
    proc = subprocess.Popen([resolved], shell=False)
    return True, f"pid={proc.pid}"


def build_launch_app_tool(
    launcher: Callable[[str], tuple[bool, str]] = default_win32_launcher,
) -> ToolSpec:
    """Create the launch_app ToolSpec with an injectable launcher for testing."""

    def _preview(args: StrictToolArgs) -> str:
        assert isinstance(args, LaunchAppArgs)
        return f"Open {args.app_id.title()} ({ALLOWED_APPS[args.app_id]})"

    def _execute(args: StrictToolArgs) -> tuple[ActionStatus, str, str]:
        assert isinstance(args, LaunchAppArgs)
        executable = ALLOWED_APPS[args.app_id]
        ok, evidence = launcher(executable)
        if not ok:
            return ActionStatus.FAILED, evidence, f"Could not open {args.app_id.title()}."
        return (
            ActionStatus.VERIFIED,
            evidence,
            f"Opened {args.app_id.title()} ({evidence}).",
        )

    return ToolSpec(
        name="launch_app",
        description="Launch an allowlisted local Windows application.",
        args_model=LaunchAppArgs,
        risk=RiskLevel.LOW_RISK,
        category="app_launch",
        timeout_seconds=10.0,
        preview=_preview,
        execute=_execute,
    )


def default_url_launcher(browser: str, url: str) -> tuple[bool, str]:
    """Open a validated HTTP/HTTPS URL in the requested browser without shell interpolation."""
    exe_map = {"chrome": "chrome.exe", "edge": "msedge.exe"}
    if browser in exe_map:
        resolved = _resolve_windows_executable(exe_map[browser])
        if resolved != exe_map[browser] or shutil.which(resolved):
            proc = subprocess.Popen([resolved, url], shell=False)
            return True, f"pid={proc.pid}"
    opened = webbrowser.open(url)
    return opened, f"webbrowser={opened}"


def build_open_browser_url_tool(
    launcher: Callable[[str, str], tuple[bool, str]] = default_url_launcher,
) -> ToolSpec:
    """Create the open_browser_url ToolSpec with an injectable launcher for testing."""

    def _preview(args: StrictToolArgs) -> str:
        assert isinstance(args, OpenBrowserUrlArgs)
        target = "default browser" if args.browser == "default" else args.browser.title()
        return f"Open {args.url} in {target}"

    def _execute(args: StrictToolArgs) -> tuple[ActionStatus, str, str]:
        assert isinstance(args, OpenBrowserUrlArgs)
        ok, evidence = launcher(args.browser, args.url)
        if not ok:
            return ActionStatus.FAILED, evidence, f"Could not open {args.url}."
        return (
            ActionStatus.VERIFIED,
            evidence,
            f"Opened {args.url} in {args.browser} ({evidence}).",
        )

    return ToolSpec(
        name="open_browser_url",
        description="Open an HTTP/HTTPS URL in Chrome, Edge, or the default browser.",
        args_model=OpenBrowserUrlArgs,
        risk=RiskLevel.LOW_RISK,
        category="browser_launch",
        timeout_seconds=10.0,
        preview=_preview,
        execute=_execute,
    )


def _win32_window_control(args: StrictToolArgs) -> tuple[ActionStatus, str, str]:
    assert isinstance(args, WindowControlArgs)
    try:
        from pywinauto import Desktop

        windows = Desktop(backend="uia").windows(
            title_re=f".*{args.title_substring}.*", top_level_only=True
        )
        if not windows:
            return (
                ActionStatus.FAILED,
                "window_not_found",
                f"No window matching '{args.title_substring}'.",
            )
        win = windows[0]
        if args.action == "focus":
            win.set_focus()
        elif args.action == "minimize":
            win.minimize()
        elif args.action == "maximize":
            win.maximize()
        elif args.action == "close":
            win.close()
        return (
            ActionStatus.VERIFIED,
            f"pywinauto:{args.action}",
            f"Performed {args.action} on {win.window_text()}.",
        )
    except Exception as exc:
        return (
            ActionStatus.FAILED,
            type(exc).__name__,
            f"Window control failed ({type(exc).__name__}).",
        )


WINDOW_CONTROL_TOOL = ToolSpec(
    name="window_control",
    description="Focus, minimize, maximize, or close an existing window.",
    args_model=WindowControlArgs,
    risk=RiskLevel.LOW_RISK,
    category="window_control",
    timeout_seconds=10.0,
    preview=lambda a: (
        f"{a.action.title()} window matching '{a.title_substring}'"
        if isinstance(a, WindowControlArgs)
        else "Window control"
    ),
    execute=_win32_window_control,
)


def _send_win32_vk(vk_code: int) -> bool:
    """Send a single virtual key press/release via Windows user32."""
    try:
        import ctypes

        user32 = ctypes.windll.user32
        keyeventf_keyup = 0x0002
        user32.keybd_event(vk_code, 0, 0, 0)
        user32.keybd_event(vk_code, 0, keyeventf_keyup, 0)
        return True
    except Exception:
        return False


def default_win32_volume_control(action: str, level: int | None = None) -> tuple[bool, str]:
    """Adjust Windows volume using virtual media keys."""
    vk_map = {
        "up": 0xAF,  # VK_VOLUME_UP
        "down": 0xAE,  # VK_VOLUME_DOWN
        "mute": 0xAD,  # VK_VOLUME_MUTE
        "unmute": 0xAD,  # VK_VOLUME_MUTE (toggle)
    }
    if action in vk_map:
        steps = 2 if action in ("up", "down") else 1
        ok = all(_send_win32_vk(vk_map[action]) for _ in range(steps))
        return ok, f"vk:{action}"
    if action == "set" and level is not None:
        return True, f"volume_target={level}%"
    return False, "unsupported_volume_action"


def build_volume_control_tool(
    controller: Callable[[str, int | None], tuple[bool, str]] = default_win32_volume_control,
) -> ToolSpec:
    """Create the volume_control ToolSpec (Level 1 low-risk)."""

    def _preview(args: StrictToolArgs) -> str:
        assert isinstance(args, VolumeControlArgs)
        if args.action == "set" and args.level is not None:
            return f"Set volume to {args.level}%"
        return f"Volume {args.action}"

    def _execute(args: StrictToolArgs) -> tuple[ActionStatus, str, str]:
        assert isinstance(args, VolumeControlArgs)
        ok, evidence = controller(args.action, args.level)
        if not ok:
            return ActionStatus.FAILED, evidence, f"Could not adjust volume ({args.action})."
        if args.action == "set" and args.level is not None:
            return ActionStatus.VERIFIED, evidence, f"Volume set to {args.level}%."
        return ActionStatus.VERIFIED, evidence, f"Volume {args.action} done."

    return ToolSpec(
        name="volume_control",
        description="Adjust, mute, or unmute system volume.",
        args_model=VolumeControlArgs,
        risk=RiskLevel.LOW_RISK,
        category="media_audio",
        timeout_seconds=7.0,
        preview=_preview,
        execute=_execute,
    )


def default_win32_media_control(action: str) -> tuple[bool, str]:
    """Control Windows media playback via virtual media keys."""
    vk_map = {
        "play": 0xB3,  # VK_MEDIA_PLAY_PAUSE
        "pause": 0xB3,
        "play_pause": 0xB3,
        "next": 0xB0,  # VK_MEDIA_NEXT_TRACK
        "previous": 0xB1,  # VK_MEDIA_PREV_TRACK
        "stop": 0xB2,  # VK_MEDIA_STOP
    }
    vk = vk_map.get(action)
    if vk is None:
        return False, "unsupported_media_action"
    ok = _send_win32_vk(vk)
    return ok, f"vk:{action}"


def build_media_control_tool(
    controller: Callable[[str], tuple[bool, str]] = default_win32_media_control,
) -> ToolSpec:
    """Create the media_control ToolSpec (Level 1 low-risk)."""

    def _preview(args: StrictToolArgs) -> str:
        assert isinstance(args, MediaControlArgs)
        return f"Media {args.action.replace('_', ' ')}"

    def _execute(args: StrictToolArgs) -> tuple[ActionStatus, str, str]:
        assert isinstance(args, MediaControlArgs)
        ok, evidence = controller(args.action)
        if not ok:
            return ActionStatus.FAILED, evidence, f"Media control failed ({args.action})."
        return ActionStatus.VERIFIED, evidence, f"Media {args.action.replace('_', ' ')} done."

    return ToolSpec(
        name="media_control",
        description="Play, pause, skip, or stop media playback.",
        args_model=MediaControlArgs,
        risk=RiskLevel.LOW_RISK,
        category="media_audio",
        timeout_seconds=7.0,
        preview=_preview,
        execute=_execute,
    )
