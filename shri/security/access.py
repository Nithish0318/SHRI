"""Local capability grants, separate from single-action approvals."""

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

LABELS = {
    "mic": "Microphone",
    "screen": "Local screen observation",
    "mouse": "Mouse and UI navigation",
    "keyboard": "Keyboard and draft editing",
    "apps": "Installed applications",
    "browser": "Browser automation",
    "files": "Approved folders only",
    "clipboard": "Clipboard",
    "background": "Run in system tray",
    "vision": "Cloud vision (requires separate send approval)",
}
MODES = ("Standard", "Trusted Desktop", "Read Only")
GROUPS = {
    "apps": (
        "launch_app window_control desktop_control ui_inspect ui_scroll ui_type "
        "ui_key ui_click ui_invoke navigate tally_status tally_lookup "
        "tally_create_ledger_draft tally_submit_ledger"
    ),
    "screen": "ui_inspect ui_scroll ui_type ui_key ui_click ui_invoke screen_capture navigate",
    "mouse": "ui_scroll ui_click ui_invoke",
    "keyboard": "ui_type ui_key",
    "files": (
        "search_files approved_folder_access copy_file delete_file "
        "bulk_file_modify organize_folder undo_file_ops spreadsheet_analyze"
    ),
    "browser": "open_browser_url youtube_play browser_open_page browser_fill_form",
    "clipboard": "read_clipboard",
}
READS = {
    "system_status",
    "read_time",
    "search_files",
    "read_clipboard",
    "screen_capture",
    "ui_inspect",
    "tally_status",
    "tally_lookup",
    "spreadsheet_analyze",
}
ROUTINE = {
    "launch_app",
    "ui_inspect",
    "ui_scroll",
    "search_files",
    "media_control",
    "volume_control",
    "youtube_play",
    "navigate",
}


@dataclass
class Access:
    path: Path | None = None
    mode: str = "Standard"
    grants: set[str] = field(default_factory=set)
    generation: int = 0
    configured: bool = False
    roots: Callable[[], list[Path]] = field(default=lambda: [])

    def __post_init__(self) -> None:
        if self.path and self.path.exists():
            self.configured = True
            try:
                data = json.loads(self.path.read_text(encoding="utf8"))
                if data["mode"] in MODES and isinstance(data["grants"], list):
                    self.grants = set(LABELS).intersection(data["grants"])
                    self.mode = data["mode"]
            except (OSError, KeyError, ValueError, TypeError):
                self.grants.clear()

    def save(self, mode: str, grants: set[str]) -> None:
        if mode not in MODES or grants - set(LABELS):
            raise ValueError("Invalid permissions")
        if self.path:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(dict(mode=mode, grants=sorted(grants))), encoding="utf8")
            tmp.replace(self.path)
        self.mode, self.grants, self.configured = mode, set(grants), True
        self.generation += 1

    def has(self, name: str) -> bool:
        return not self.configured or name in self.grants

    def allows(self, tool: str, args: dict[str, object]) -> bool:
        if (
            self.mode == "Read Only"
            and tool not in READS
            and not (
                tool == "desktop_control"
                and args.get("action") == "active_window"
                or tool == "window_control"
                and args.get("action") == "list"
            )
        ):
            return False
        required = {k for k, v in GROUPS.items() if tool in v.split()}
        if self.configured and (
            tool == "spreadsheet_analyze"
            or tool == "desktop_control"
            and args.get("action") == "open_folder"
        ):
            if not self.has("files") or self.mode == "Read Only" and args.get("output_copy_path"):
                return False
            values = [args.get("path") or args.get("target"), args.get("output_copy_path")]
            roots = [r.resolve() for r in self.roots()]
            if not values[0] or not roots:
                return False
            for value in values:
                if value:
                    path = Path(str(value))
                    if (
                        not path.is_absolute()
                        or str(path).startswith("\\\\")
                        or not any(path.resolve().is_relative_to(r) for r in roots)
                    ):
                        return False
        if tool == "navigate":
            required.add("keyboard" if args.get("field") else "mouse")
        if tool == "desktop_control":
            required.add("files" if args.get("action") == "open_folder" else "screen")
        if tool == "window_control":
            required.add("screen")
        return all(self.has(k) for k in required)

    def routine(self, tool: str, args: dict[str, object]) -> bool:
        if self.mode == "Trusted Desktop" and tool == "open_browser_url":
            url = urlparse(str(args.get("url", "")))
            return (
                url.scheme == "https"
                and bool(url.hostname)
                and not (url.username or url.query or url.fragment or url.path.strip("/"))
            )
        return self.mode == "Trusted Desktop" and (
            tool in ROUTINE
            or (
                tool == "window_control"
                and args.get("action") in {"focus", "minimize", "maximize", "restore", "list"}
            )
        )
