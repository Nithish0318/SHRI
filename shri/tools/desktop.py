"""Verified Windows launches and narrowly scoped foreground operations."""

from __future__ import annotations

import os
import subprocess
import time
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from typing import Literal

from pydantic import Field

from shri.core.apps import Application, key
from shri.core.cancellation import checkpoint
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
        checkpoint()
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
    with suppress(Exception):
        checkpoint()
        win32gui.SetForegroundWindow(hwnd)
    if win32gui.GetForegroundWindow() != hwnd:
        with suppress(Exception):
            from pywinauto import Desktop

            checkpoint()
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
        checkpoint()
        os.startfile("shell:AppsFolder\\" + app.target)
    else:
        exe = executable(app.target)
        if not exe or str(exe) != app.target:
            return (
                ActionStatus.FAILED,
                "missing",
                "Application changed. Refresh Application Manager.",
            )
        checkpoint()
        subprocess.Popen([str(exe)], shell=False, cwd=str(exe.parent))
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        checkpoint()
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
    if action == "list":
        titles = [f"- {w[1]}" for w in entries[:25]]
        return (
            ActionStatus.VERIFIED,
            f"windows={len(entries)}",
            "Open windows:\n" + ("\n".join(titles) if titles else "(none)"),
        )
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
    elif action == "restore":
        checkpoint()
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        ok = not bool(win32gui.IsIconic(hwnd))
    elif action == "close":
        checkpoint()
        Desktop(backend="win32").window(handle=hwnd).close()
        ok = not win32gui.IsWindow(hwnd)
    else:
        style = win32con.SW_MINIMIZE if action == "minimize" else win32con.SW_MAXIMIZE
        checkpoint()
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
        from win32comext.shell import shell, shellcon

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
        checkpoint()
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


_BLOCKED_TYPING_PROCESSES: frozenset[str] = frozenset(
    {
        "cmd.exe",
        "powershell.exe",
        "pwsh.exe",
        "windowsterminal.exe",
        "wt.exe",
        "conhost.exe",
        "credentialuibroker.exe",
        "consent.exe",
        "lockapp.exe",
    }
)


def default_foreground_info() -> tuple[int, str, str]:
    """Return (hwnd, title, process_exe_name) for the current foreground window."""
    try:
        import psutil
        import win32gui
        import win32process

        hwnd = int(win32gui.GetForegroundWindow())
        if not hwnd:
            return 0, "", ""
        title = win32gui.GetWindowText(hwnd) or ""
        pid = win32process.GetWindowThreadProcessId(hwnd)[1]
        proc_name = Path(psutil.Process(pid).exe()).name.lower() if pid else ""
        return hwnd, title, proc_name
    except Exception:
        return 0, "", ""


class UiInspectArgs(StrictToolArgs):
    title_substring: str = Field(min_length=1, max_length=120)
    limit: int = Field(default=30, ge=1, le=80)


class UiInvokeArgs(StrictToolArgs):
    title_substring: str = Field(min_length=1, max_length=120)
    control_name: str = Field(min_length=1, max_length=120)
    control_type: str = Field(default="", max_length=60)


class UiTypeArgs(StrictToolArgs):
    title_substring: str = Field(min_length=1, max_length=120)
    text: str = Field(min_length=1, max_length=2000)
    expected_hwnd: int | None = None
    control_name: str = Field(default="", max_length=120)


def _default_ui_inspect(title_substring: str, limit: int) -> Outcome:
    import win32gui
    from pywinauto import Desktop

    from shri.tools.win_ocr import ocr_window_region

    matches = [w for w in windows() if title_substring.casefold() in w[1].casefold()]
    if len(matches) != 1:
        return (
            ActionStatus.FAILED,
            "window_not_unique",
            "Specify one visible window to inspect.",
        )
    hwnd = matches[0][0]
    w_left, w_top, w_right, w_bottom = win32gui.GetWindowRect(hwnd)
    window = Desktop(backend="uia").window(handle=hwnd)
    items: list[str] = []
    for ctrl in window.descendants():
        with suppress(Exception):
            name = (ctrl.element_info.name or "").strip()
            ctype = (ctrl.element_info.control_type or "").strip()
            if name and ctrl.is_visible() and not ctrl.element_info.element.CurrentIsPassword:
                rect = ctrl.rectangle()
                cx = int((rect.left + rect.right) / 2) - w_left
                cy = int((rect.top + rect.bottom) / 2) - w_top
                items.append(f"[UIA] {ctype}: {name} @ ({cx},{cy})")
                if len(items) >= limit:
                    break

    # Hybrid fallback: if UIA exposes fewer than 3 controls (e.g. TallyPrime, Chrome web canvas),
    # run Windows built-in OCR on the cropped window bounds.
    if len(items) < 3:
        with suppress(Exception):
            _bounds, ocr_lines = ocr_window_region(hwnd)
            for ln in ocr_lines:
                items.append(f"[OCR] {ln.text} @ ({ln.cx},{ln.cy})")
                if len(items) >= limit:
                    break

    if not items:
        return (
            ActionStatus.FAILED,
            "unsupported_ui",
            f"No usable semantic controls or OCR text found for '{matches[0][1]}'.",
        )
    return ActionStatus.VERIFIED, f"controls={len(items)}", "\n".join(items)


def _default_ui_invoke(title_substring: str, control_name: str, control_type: str) -> Outcome:
    from pywinauto import Desktop

    matches = [w for w in windows() if title_substring.casefold() in w[1].casefold()]
    if len(matches) != 1:
        return ActionStatus.FAILED, "window_not_unique", "Specify one visible window."
    window = Desktop(backend="uia").window(handle=matches[0][0])
    found = []
    for ctrl in window.descendants():
        with suppress(Exception):
            name = (ctrl.element_info.name or "").strip()
            ctype = (ctrl.element_info.control_type or "").strip()
            if (
                name.casefold() == control_name.casefold()
                and ctrl.is_visible()
                and ctrl.is_enabled()
            ) and (not control_type or ctype.casefold() == control_type.casefold()):
                found.append(ctrl)
    if not found:
        for ctrl in window.descendants():
            with suppress(Exception):
                name = (ctrl.element_info.name or "").strip()
                ctype = (ctrl.element_info.control_type or "").strip()
                if (
                    control_name.casefold() in name.casefold()
                    and ctrl.is_visible()
                    and ctrl.is_enabled()
                ) and (not control_type or ctype.casefold() == control_type.casefold()):
                    found.append(ctrl)
    if len(found) != 1:
        return (
            ActionStatus.FAILED,
            "control_not_unique" if found else "unsupported_ui",
            f"Could not uniquely resolve control '{control_name}'.",
        )
    target_ctrl = found[0]
    checkpoint()
    target_ctrl.invoke()
    return (
        ActionStatus.SUBMITTED,
        "uia_dispatch",
        "Control invoked. Verify the result in the application.",
    )


def _default_send_text_chunk(chunk: str) -> bool:
    try:
        from pywinauto.keyboard import send_keys

        # Escape pywinauto special characters so literal text is typed safely.
        escaped = "".join("{" + ch + "}" if ch in "{}+^%~()" else ch for ch in chunk)
        checkpoint()
        send_keys(escaped, with_spaces=True, pause=0.0)
        return True
    except Exception:
        return False


def build_ui_inspect_tool(
    inspector: Callable[[str, int], Outcome] | None = None,
) -> ToolSpec:
    fn = inspector or _default_ui_inspect

    def _execute(args: StrictToolArgs) -> Outcome:
        assert isinstance(args, UiInspectArgs)
        return fn(args.title_substring, args.limit)

    return ToolSpec(
        name="ui_inspect",
        description="Inspect semantic UI Automation controls in a selected window.",
        args_model=UiInspectArgs,
        risk=RiskLevel.MEDIUM_RISK,
        category="ui_automation",
        timeout_seconds=10.0,
        preview=lambda a: (
            f"Inspect controls in '{a.title_substring}'"
            if isinstance(a, UiInspectArgs)
            else "Inspect UI"
        ),
        execute=_execute,
    )


def build_ui_invoke_tool(
    invoker: Callable[[str, str, str], Outcome] | None = None,
) -> ToolSpec:
    fn = invoker or _default_ui_invoke

    def _execute(args: StrictToolArgs) -> Outcome:
        assert isinstance(args, UiInvokeArgs)
        return fn(args.title_substring, args.control_name, args.control_type)

    return ToolSpec(
        name="ui_invoke",
        description="Invoke or toggle a named UI control in a selected window.",
        args_model=UiInvokeArgs,
        risk=RiskLevel.MEDIUM_RISK,
        category="ui_automation",
        timeout_seconds=10.0,
        preview=lambda a: (
            f"Invoke '{a.control_name}' in '{a.title_substring}'"
            if isinstance(a, UiInvokeArgs)
            else "Invoke UI"
        ),
        execute=_execute,
    )


def build_ui_type_tool(
    foreground_checker: Callable[[], tuple[int, str, str]] | None = None,
    chunk_sender: Callable[[str], bool] | None = None,
    chunk_size: int = 16,
) -> ToolSpec:
    """Create a foreground-guarded literal text typing tool (aborts on focus change)."""
    check_fg = foreground_checker or default_foreground_info
    send_chunk = chunk_sender or _default_send_text_chunk

    def _execute(args: StrictToolArgs) -> Outcome:
        assert isinstance(args, UiTypeArgs)
        hwnd, title, proc = check_fg()
        if not hwnd or not title:
            return ActionStatus.FAILED, "no_foreground", "No verified foreground window."
        if proc.lower() in _BLOCKED_TYPING_PROCESSES:
            return (
                ActionStatus.DENIED,
                "blocked_foreground_process",
                f"Refused to type into protected/terminal window ({proc}).",
            )
        if args.expected_hwnd is not None and hwnd != args.expected_hwnd:
            return (
                ActionStatus.FAILED,
                "foreground_changed",
                "Input aborted: foreground window changed before typing.",
            )
        if args.title_substring.casefold() not in title.casefold():
            return (
                ActionStatus.FAILED,
                "foreground_mismatch",
                f"Input aborted: active window '{title}' does not match '{args.title_substring}'.",
            )
        expected_hwnd = args.expected_hwnd if args.expected_hwnd is not None else hwnd
        typed_chars = 0
        text = args.text
        if chunk_sender is None:
            from pywinauto import Desktop

            root = Desktop(backend="uia").window(handle=hwnd)
            fields = [
                c
                for c in root.descendants()
                if c.element_info.control_type in {"Edit", "Document"} and c.has_keyboard_focus()
            ]
            if (
                not text.isprintable()
                or len(fields) != 1
                or fields[0].element_info.element.CurrentIsPassword
                or args.control_name
                and fields[0].element_info.name.casefold() != args.control_name.casefold()
            ):
                return (
                    ActionStatus.DENIED,
                    "unverified_field",
                    "Focus a non-sensitive editable field.",
                )
        for i in range(0, len(text), max(1, chunk_size)):
            cur_hwnd, cur_title, cur_proc = check_fg()
            if (
                cur_hwnd != expected_hwnd
                or cur_proc.lower() in _BLOCKED_TYPING_PROCESSES
                or args.title_substring.casefold() not in cur_title.casefold()
            ):
                return (
                    ActionStatus.FAILED,
                    "foreground_changed",
                    f"Input aborted after {typed_chars} chars: foreground window changed.",
                )
            chunk = text[i : i + max(1, chunk_size)]
            checkpoint()
            if not send_chunk(chunk):
                return ActionStatus.FAILED, "type_failed", "Failed to send text to control."
            typed_chars += len(chunk)
        if chunk_sender is None:
            from pywinauto import Desktop

            time.sleep(0.08)
            with suppress(Exception):
                focused = [
                    c
                    for c in Desktop(backend="uia").window(handle=hwnd).descendants()
                    if c.element_info.control_type in {"Edit", "Document"}
                    and c.has_keyboard_focus()
                    and not c.element_info.element.CurrentIsPassword
                ]
                if len(focused) == 1 and text in focused[0].iface_value.CurrentValue:
                    return (
                        ActionStatus.VERIFIED,
                        "uia_readback",
                        "Verified text in the focused field.",
                    )
            return ActionStatus.SUBMITTED, "typed", "Input sent. Check the field."
        return ActionStatus.VERIFIED, f"typed={typed_chars}", f"Typed {typed_chars} chars."

    return ToolSpec(
        name="ui_type",
        description="Type literal text into a verified foreground window with focus guard.",
        args_model=UiTypeArgs,
        risk=RiskLevel.MEDIUM_RISK,
        category="ui_automation",
        timeout_seconds=12.0,
        preview=lambda a: (
            f"Type {len(a.text)} chars into '{a.title_substring}'"
            if isinstance(a, UiTypeArgs)
            else "Type text"
        ),
        execute=_execute,
    )


class UiClickArgs(StrictToolArgs):
    """Click a UI element by OCR/UIA text label or window-relative (x, y) coordinates."""

    title_substring: str = Field(min_length=1, max_length=120)
    text_query: str = Field(default="", max_length=120)
    x: int | None = Field(default=None, ge=0, le=10000)
    y: int | None = Field(default=None, ge=0, le=10000)
    button: Literal["left", "right", "double"] = "left"


class UiKeyArgs(StrictToolArgs):
    """Press a safe navigation or editing key/shortcut inside a verified window."""

    title_substring: str = Field(min_length=1, max_length=120)
    keys: str = Field(min_length=1, max_length=40)


class UiScrollArgs(StrictToolArgs):
    """Scroll up or down inside a verified target window."""

    title_substring: str = Field(min_length=1, max_length=120)
    direction: Literal["up", "down"] = "down"
    clicks: int = Field(default=3, ge=1, le=20)


_SAFE_KEY_MAP: dict[str, str] = {
    "enter": "{ENTER}",
    "return": "{ENTER}",
    "tab": "{TAB}",
    "shift+tab": "+{TAB}",
    "escape": "{ESC}",
    "esc": "{ESC}",
    "backspace": "{BACKSPACE}",
    "delete": "{DELETE}",
    "space": " ",
    "up": "{UP}",
    "down": "{DOWN}",
    "left": "{LEFT}",
    "right": "{RIGHT}",
    "home": "{HOME}",
    "end": "{END}",
    "pageup": "{PGUP}",
    "pagedown": "{PGDN}",
    "ctrl+a": "^a",
    "ctrl+c": "^c",
    "ctrl+v": "^v",
    "ctrl+f": "^f",
    "ctrl+l": "^l",
    "ctrl+k": "^k",
    "ctrl+enter": "^{ENTER}",
    "alt+enter": "%{ENTER}",
}


def _default_window_bounds_and_focus(
    title_substring: str,
) -> tuple[int, str, str, tuple[int, int, int, int]] | None:
    import win32gui

    matches = [w for w in windows() if title_substring.casefold() in w[1].casefold()]
    if len(matches) != 1:
        return None
    hwnd, title, exe_path = matches[0]
    if not focus(hwnd):
        return None
    left, top, right, bottom = win32gui.GetWindowRect(hwnd)
    return (
        hwnd,
        title,
        Path(exe_path).name.lower(),
        (left, top, max(1, right - left), max(1, bottom - top)),
    )


def _default_mouse_click(abs_x: int, abs_y: int, button: str) -> bool:
    try:
        from pywinauto import mouse

        if button == "double":
            checkpoint()
            mouse.double_click(button="left", coords=(abs_x, abs_y))
        elif button == "right":
            checkpoint()
            mouse.right_click(coords=(abs_x, abs_y))
        else:
            checkpoint()
            mouse.click(button="left", coords=(abs_x, abs_y))
        return True
    except Exception:
        return False


def _default_mouse_scroll(abs_x: int, abs_y: int, wheel_dist: int) -> bool:
    try:
        from pywinauto import mouse

        checkpoint()
        mouse.scroll(coords=(abs_x, abs_y), wheel_dist=wheel_dist)
        return True
    except Exception:
        return False


def _default_send_hotkey(seq: str) -> bool:
    try:
        from pywinauto.keyboard import send_keys

        checkpoint()
        send_keys(seq, with_spaces=True, pause=0.02)
        return True
    except Exception:
        return False


def build_ui_click_tool(
    window_resolver: Callable[[str], tuple[int, str, str, tuple[int, int, int, int]] | None]
    | None = None,
    ocr_finder: Callable[[int, str], tuple[int, int] | None] | None = None,
    clicker: Callable[[int, int, str], bool] | None = None,
    foreground_checker: Callable[[], tuple[int, str, str]] | None = None,
) -> ToolSpec:
    """Create a foreground-guarded mouse click tool using OCR text or window-relative (x, y)."""
    resolve_win = window_resolver or _default_window_bounds_and_focus
    do_click = clicker or _default_mouse_click
    check_fg = foreground_checker or default_foreground_info

    def _default_ocr_find(hwnd: int, query: str) -> tuple[int, int] | None:
        from shri.tools.win_ocr import find_ocr_target, ocr_window_region

        _b, lines = ocr_window_region(hwnd)
        hit = find_ocr_target(lines, query)
        return (hit.cx, hit.cy) if hit else None

    find_text = ocr_finder or _default_ocr_find

    def _execute(args: StrictToolArgs) -> Outcome:
        assert isinstance(args, UiClickArgs)
        info = resolve_win(args.title_substring)
        if info is None:
            return ActionStatus.FAILED, "window_not_unique", "Specify one visible window to click."
        hwnd, _title, proc, (w_left, w_top, w_width, w_height) = info
        if proc in _BLOCKED_TYPING_PROCESSES:
            return (
                ActionStatus.DENIED,
                "blocked_foreground_process",
                f"Refused to click inside protected/terminal window ({proc}).",
            )

        rel_x, rel_y = args.x, args.y
        if (rel_x is None or rel_y is None) and args.text_query.strip():
            # Try UIA first, then Windows OCR
            found_xy = find_text(hwnd, args.text_query.strip())
            if found_xy is None:
                return (
                    ActionStatus.FAILED,
                    "target_not_found",
                    f"Could not find '{args.text_query}' inside '{args.title_substring}'.",
                )
            rel_x, rel_y = found_xy

        if rel_x is None or rel_y is None:
            return (
                ActionStatus.FAILED,
                "missing_coords",
                "Provide text_query or (x, y) coordinates.",
            )
        if not (0 <= rel_x < w_width and 0 <= rel_y < w_height):
            return (
                ActionStatus.FAILED,
                "out_of_bounds",
                f"Coordinates ({rel_x},{rel_y}) are outside window bounds ({w_width}x{w_height}).",
            )

        cur_hwnd, _cur_title, cur_proc = check_fg()
        if cur_hwnd != hwnd or cur_proc.lower() in _BLOCKED_TYPING_PROCESSES:
            return (
                ActionStatus.FAILED,
                "foreground_changed",
                "Click aborted: foreground window changed.",
            )

        checkpoint()
        if not do_click(w_left + rel_x, w_top + rel_y, args.button):
            return ActionStatus.FAILED, "click_failed", "Mouse click failed."
        if clicker is None:
            return ActionStatus.SUBMITTED, "click_sent", "Click sent. Check the window."
        label = args.text_query or f"({rel_x},{rel_y})"
        return ActionStatus.VERIFIED, f"clicked:{rel_x},{rel_y}", f"Clicked {label}."

    return ToolSpec(
        name="ui_click",
        description=(
            "Click a text label (via OCR) or window-relative (x,y) inside a verified window."
        ),
        args_model=UiClickArgs,
        risk=RiskLevel.MEDIUM_RISK,
        category="ui_automation",
        timeout_seconds=15.0,
        preview=lambda a: (
            f"Click '{a.text_query or f'({a.x},{a.y})'}' in '{a.title_substring}'"
            if isinstance(a, UiClickArgs)
            else "Click UI"
        ),
        execute=_execute,
    )


def build_ui_key_tool(
    foreground_checker: Callable[[], tuple[int, str, str]] | None = None,
    key_sender: Callable[[str], bool] | None = None,
) -> ToolSpec:
    """Send an allowlisted navigation/editing key or shortcut to a verified foreground window."""
    check_fg = foreground_checker or default_foreground_info
    send_key = key_sender or _default_send_hotkey

    def _execute(args: StrictToolArgs) -> Outcome:
        assert isinstance(args, UiKeyArgs)
        norm = args.keys.strip().lower().replace(" ", "")
        seq = _SAFE_KEY_MAP.get(norm)
        if seq is None:
            return (
                ActionStatus.DENIED,
                "unsupported_key",
                f"Key '{args.keys}' is not in the safe navigation/editing allowlist.",
            )
        hwnd, title, proc = check_fg()
        if not hwnd or not title:
            return ActionStatus.FAILED, "no_foreground", "No verified foreground window."
        if proc.lower() in _BLOCKED_TYPING_PROCESSES:
            return (
                ActionStatus.DENIED,
                "blocked_foreground_process",
                f"Refused to send keys to protected/terminal window ({proc}).",
            )
        if args.title_substring.casefold() not in title.casefold():
            return (
                ActionStatus.FAILED,
                "foreground_mismatch",
                f"Key aborted: active window '{title}' does not match '{args.title_substring}'.",
            )
        checkpoint()
        if not send_key(seq):
            return ActionStatus.FAILED, "key_failed", f"Failed to send '{args.keys}'."
        if key_sender is None:
            return ActionStatus.SUBMITTED, "key_sent", "Key sent. Check the active window."
        return ActionStatus.VERIFIED, f"key:{norm}", f"Pressed '{args.keys}'."

    return ToolSpec(
        name="ui_key",
        description=(
            "Press a safe key or shortcut (enter, tab, escape, ctrl+f, ctrl+l) in a window."
        ),
        args_model=UiKeyArgs,
        risk=RiskLevel.MEDIUM_RISK,
        category="ui_automation",
        timeout_seconds=8.0,
        preview=lambda a: (
            f"Press '{a.keys}' in '{a.title_substring}'"
            if isinstance(a, UiKeyArgs)
            else "Press key"
        ),
        execute=_execute,
    )


def build_ui_scroll_tool(
    window_resolver: Callable[[str], tuple[int, str, str, tuple[int, int, int, int]] | None]
    | None = None,
    scroller: Callable[[int, int, int], bool] | None = None,
) -> ToolSpec:
    """Scroll up or down inside a verified target window."""
    resolve_win = window_resolver or _default_window_bounds_and_focus
    do_scroll = scroller or _default_mouse_scroll

    def _execute(args: StrictToolArgs) -> Outcome:
        assert isinstance(args, UiScrollArgs)
        info = resolve_win(args.title_substring)
        if info is None:
            return ActionStatus.FAILED, "window_not_unique", "Specify one visible window to scroll."
        _hwnd, _title, proc, (w_left, w_top, w_width, w_height) = info
        if proc in _BLOCKED_TYPING_PROCESSES:
            return (
                ActionStatus.DENIED,
                "blocked_foreground_process",
                f"Refused to scroll protected/terminal window ({proc}).",
            )
        wheel = args.clicks if args.direction == "up" else -args.clicks
        cx = w_left + w_width // 2
        cy = w_top + w_height // 2

        def position() -> tuple[int, ...]:
            from pywinauto import Desktop

            with suppress(Exception):
                root = Desktop(backend="uia").window(handle=_hwnd)
                with suppress(Exception):
                    bars = tuple(
                        int(c.iface_range_value.CurrentValue)
                        for c in root.descendants(control_type="ScrollBar")
                        if c.is_visible()
                    )
                    if bars:
                        return bars
                return tuple(
                    int(c.rectangle().top) for c in root.descendants(control_type="ListItem")[:5]
                )
            return ()

        before = position() if scroller is None else ()
        if scroller is None and default_foreground_info()[0] != _hwnd:
            return ActionStatus.FAILED, "focus_changed", "Window focus changed."
        checkpoint()
        if not do_scroll(cx, cy, wheel):
            return ActionStatus.FAILED, "scroll_failed", "Mouse scroll failed."
        if scroller is None:
            time.sleep(0.12)
            after = position()
            if not before or not after or before == after:
                return ActionStatus.SUBMITTED, "scroll_sent", "Scroll sent. Check the window."
        return (
            ActionStatus.VERIFIED,
            f"scroll:{args.direction}:{args.clicks}",
            f"Scrolled {args.direction}.",
        )

    return ToolSpec(
        name="ui_scroll",
        description="Scroll up or down inside a verified target window.",
        args_model=UiScrollArgs,
        risk=RiskLevel.MEDIUM_RISK,
        category="ui_automation",
        timeout_seconds=8.0,
        preview=lambda a: (
            f"Scroll {a.direction} in '{a.title_substring}'"
            if isinstance(a, UiScrollArgs)
            else "Scroll UI"
        ),
        execute=_execute,
    )
