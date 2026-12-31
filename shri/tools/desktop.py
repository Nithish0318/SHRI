"""Verified Windows launches and narrowly scoped foreground operations."""

from __future__ import annotations

import os
import subprocess
import time
from contextlib import suppress
from pathlib import Path
from typing import Literal

from pydantic import Field

from shri.core.apps import Application, key
from shri.core.models import ActionStatus
from shri.security.policy import RiskLevel
from shri.tools.app_discovery import executable, local_path
from shri.tools.registry import StrictToolArgs, ToolSpec

Outcome = tuple[ActionStatus, str, str]


def windows() -> list[tuple[int, str, str]]:
    import psutil
    import win32gui
    import win32process

    result = []

    def collect(hwnd: int, _: object) -> bool:
        if win32gui.GetClassName(hwnd) in {"Progman", "WorkerW", "Shell_TrayWnd"}:
            return True
        if win32gui.IsWindowVisible(hwnd) and (title := win32gui.GetWindowText(hwnd)):
            with suppress(Exception):
                pid = win32process.GetWindowThreadProcessId(hwnd)[1]
                result.append((hwnd, title, psutil.Process(pid).exe()))
        return True

    win32gui.EnumWindows(collect, None)
    return result


def owns(app: Application, path: str) -> bool:
    if app.packaged:
        family = app.target.split("!")[0]
        name, publisher = family.rsplit("_", 1)
        return any(
            part.lower().startswith(name.lower() + "_")
            and part.lower().endswith("_" + publisher.lower())
            for part in Path(path).parts
        )
    return os.path.normcase(path) == os.path.normcase(app.target)


def focus(hwnd: int) -> bool:
    import win32con
    import win32gui

    if win32gui.IsIconic(hwnd):
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
    with suppress(Exception):
        win32gui.SetForegroundWindow(hwnd)
    if win32gui.GetForegroundWindow() != hwnd:
        with suppress(Exception):
            from pywinauto import Desktop

            Desktop(backend="win32").window(handle=hwnd).set_focus()
    return bool(win32gui.GetForegroundWindow() == hwnd)


def launch(app: Application) -> Outcome:
    import win32gui

    before = windows()

    for hwnd, _, path in before:
        if owns(app, path):
            if focus(hwnd):
                return ActionStatus.VERIFIED, "foreground", "Focused " + app.name + "."
            return (
                ActionStatus.FAILED,
                "focus_denied",
                app.name + " is open. Windows prevented focus.",
            )
    if app.packaged:
        # Shell namespace ID originates solely from AppsFolder, never user-supplied arguments.
        os.startfile("shell:AppsFolder\\" + app.target)
    else:
        exe = executable(app.target)
        if not exe or str(exe) != app.target:
            return (
                ActionStatus.FAILED,
                "missing",
                "Application changed. Refresh Application Manager.",
            )
        subprocess.Popen([str(exe)], shell=False, cwd=str(exe.parent))
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        for hwnd, title, path in windows():
            if (
                (
                    owns(app, path)
                    or (
                        app.packaged
                        and Path(path).name.lower() == "applicationframehost.exe"
                        and key(app.name) == key(title)
                        and hwnd not in {w[0] for w in before}
                    )
                )
                and win32gui.IsWindow(hwnd)
                and win32gui.IsWindowVisible(hwnd)
            ):
                return ActionStatus.VERIFIED, "visible_window", "Opened " + app.name + "."
        time.sleep(0.25)
    return ActionStatus.UNKNOWN, "no_window", "Could not verify a window for " + app.name + "."


def window_action(title: str, action: str, app: Application | None = None) -> Outcome:
    import win32con
    import win32gui
    from pywinauto import Desktop

    entries = windows()
    candidates = [w for w in entries if owns(app, w[2])] if app else []
    if not candidates:
        candidates = [w for w in entries if title.casefold() in w[1].casefold()]
    exact = [w for w in candidates if w[1].casefold() == title.casefold()]
    if len(exact) == 1:
        candidates = exact
    if len(candidates) != 1:
        return (
            ActionStatus.FAILED,
            "ambiguous",
            "Specify one window by its full title." if candidates else "No matching window.",
        )
    hwnd = candidates[0][0]
    if action == "focus":
        ok = focus(hwnd)
    elif action == "close":
        Desktop(backend="win32").window(handle=hwnd).close()
        ok = not win32gui.IsWindow(hwnd)
    else:
        style = win32con.SW_MINIMIZE if action == "minimize" else win32con.SW_MAXIMIZE
        win32gui.ShowWindow(hwnd, style)
        ok = (
            bool(win32gui.IsIconic(hwnd))
            if action == "minimize"
            else win32gui.GetWindowPlacement(hwnd)[1] == win32con.SW_SHOWMAXIMIZED
        )
    if not ok:
        return ActionStatus.FAILED, "state_not_verified", "Could not verify the window change."
    return ActionStatus.VERIFIED, action, "Window " + action + " completed."


class DesktopArgs(StrictToolArgs):
    action: Literal["show_desktop", "active_window", "open_folder", "focus_control"]
    target: str = Field(default="", max_length=1024)
    control: str = Field(default="", max_length=120)


def desktop_action(args: StrictToolArgs) -> Outcome:
    import win32gui

    assert isinstance(args, DesktopArgs)
    if args.action == "active_window":
        title = win32gui.GetWindowText(win32gui.GetForegroundWindow())
        return ActionStatus.VERIFIED, "foreground", title or "No active window."
    if args.action == "show_desktop":
        import win32com.client

        win32com.client.Dispatch("Shell.Application").MinimizeAll()
        return ActionStatus.SUBMITTED, "minimize_all", "Requested the desktop."
    if args.action == "open_folder":
        from win32com.shell import shell, shellcon

        known = {
            "documents": shellcon.CSIDL_PERSONAL,
            "desktop": shellcon.CSIDL_DESKTOPDIRECTORY,
            "pictures": shellcon.CSIDL_MYPICTURES,
            "music": shellcon.CSIDL_MYMUSIC,
        }
        value = args.target
        if value.casefold() in known:
            value = shell.SHGetFolderPath(0, known[value.casefold()], None, 0)
        elif value.casefold() == "downloads":
            value = str(Path.home() / "Downloads")
        folder = local_path(value)
        if not folder or not folder.is_dir():
            return (
                ActionStatus.FAILED,
                "not_directory",
                "Choose an accessible local folder or drive.",
            )
        os.startfile(str(folder), "explore")
        return ActionStatus.SUBMITTED, "explore", "Opening " + str(folder)
    # Focus only. No Invoke, keyboard injection, value mutation, or external submission.
    from pywinauto import Desktop

    matches = [w for w in windows() if args.target and args.target.casefold() in w[1].casefold()]
    if len(matches) == 1 and args.control:
        window = Desktop(backend="uia").window(handle=matches[0][0])
        controls = [
            x
            for x in window.descendants()
            if x.element_info.name.casefold() == args.control.casefold()
            and x.is_visible()
            and x.is_enabled()
        ]
        if len(controls) == 1:
            controls[0].set_focus()
            if controls[0].has_keyboard_focus():
                return ActionStatus.VERIFIED, "uia_focus", "Focused " + args.control + "."
    return ActionStatus.FAILED, "not_unique", "Specify a unique visible control and window."


DESKTOP_TOOL = ToolSpec(
    "desktop_control",
    "Show desktop, inspect a window or focus a control.",
    DesktopArgs,
    RiskLevel.LOW_RISK,
    "window_control",
    10,
    lambda args: "Desktop: " + str(args.model_dump()),
    desktop_action,
)
