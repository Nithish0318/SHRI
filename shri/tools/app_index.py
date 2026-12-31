"""Local application catalog. Only fresh OS records can supply launch targets."""

from __future__ import annotations

import json
import re
import threading
import time
from collections.abc import Iterable
from dataclasses import asdict, replace
from itertools import takewhile
from pathlib import Path

from shri.core.apps import Application, key, match_apps
from shri.tools.app_discovery import discover, executable, local_path


def consolidate(
    rows: Iterable[Application], aliases: dict[str, list[str]]
) -> dict[str, Application]:
    by_target: dict[str, Application] = {}
    for row in rows:
        old = by_target.get(row.id)
        names = list(row.aliases)
        if old:
            names.extend([row.name, *old.aliases])
            row = replace(
                old,
                publisher=old.publisher or row.publisher,
                custom=old.custom or row.custom,
                trusted=old.trusted or row.trusted,
                shortcut=old.shortcut or row.shortcut,
            )
        by_target[row.id] = replace(row, aliases=tuple(dict.fromkeys(names)))
    for row in list(by_target.values()):
        path = Path(row.target)
        if not row.custom and re.fullmatch(r"\d+(?:\.\d+)+", path.parent.name):
            stable = replace(row, target=str(path.parent.parent / path.name))
            if stable.id in by_target and by_target[stable.id].name == row.name:
                del by_target[row.id]
    packages = [a for a in by_target.values() if a.packaged]
    for row in list(by_target.values()):
        if row.packaged or row.custom or "\\windowsapps\\" not in row.target.lower():
            continue
        for package in packages:
            if "\\" + package.target.split("_")[0].lower() + "_" in row.target.lower() and key(
                row.name
            ) == key(package.name):
                del by_target[row.id]
                break
    for ident, row in list(by_target.items()):
        words = re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?=[A-Z][a-z]|\b)|[0-9]+", row.name)
        names = [*row.aliases, *aliases.get(ident, [])]
        if len(words) == 2 and words[0].lower() in {"microsoft", "google", "adobe"}:
            names.append(words[1])
        if len(words) >= 3:
            names.append("".join(w[0] for w in words[:-1]) + words[-1])
        if row.packaged and row.target.startswith("windows.immersivecontrolpanel_"):
            names.append("Settings")
        if row.publisher.strip() and not row.name.lower().startswith(
            row.publisher.split()[0].lower()
        ):
            names.append(row.publisher.split()[0] + " " + row.name)
        if not row.packaged:
            parent = Path(row.target).parent.name
            if key(parent).endswith(key(row.name)) and len(key(row.name)) > 3:
                names.append(parent)
        by_target[ident] = replace(
            row, aliases=tuple(dict.fromkeys(n for n in names if n and n != row.name))
        )
    return by_target


class AppIndex:
    def __init__(self, root: Path) -> None:
        self.path = root / "applications.json"
        self.prefs = root / "application-preferences.json"
        self.apps: dict[str, Application] = {}
        self.folders: list[str] = []
        self.custom: list[str] = []
        self.aliases: dict[str, list[str]] = {}
        self.lock = threading.RLock()
        self.updated = 0.0
        self.error = ""
        self._thread: threading.Thread | None = None
        self._revision = 0
        self._closed = False
        if self.prefs.exists():
            try:
                data = json.loads(self.prefs.read_text(encoding="utf8"))
                self.folders = list(data["folders"])
                self.custom = list(data["custom"])
                self.aliases = dict(data["aliases"])
            except (OSError, ValueError, KeyError, TypeError):
                self.error = "Application preferences could not be read."

    @property
    def busy(self) -> bool:
        thread = self._thread
        return thread is not None and thread.is_alive()

    def refresh(self) -> None:
        with self.lock:
            if self._closed or self.busy:
                return
            self._thread = threading.Thread(target=self._scan, name="shri-app-index", daemon=True)
            self._thread.start()

    def _scan(self) -> None:
        try:
            while not self._closed:
                with self.lock:
                    version = self._revision
                    folders, custom, aliases = self.folders[:], self.custom[:], self.aliases.copy()
                apps = consolidate(
                    takewhile(lambda _row: not self._closed, discover(folders, custom)), aliases
                )
                with self.lock:
                    if self._closed:
                        return
                    if version != self._revision:
                        continue
                    self.apps = apps
                    self.updated = time.monotonic()
                    self.error = ""
                    self._save(self.path, [asdict(a) | {"id": a.id} for a in apps.values()])
                    self._thread = None
                    return
        except Exception as exc:
            self.error = f"Application refresh failed ({type(exc).__name__})."

    @staticmethod
    def _save(path: Path, data: object) -> None:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")
        tmp.replace(path)

    def close(self) -> None:
        self._closed = True
        thread = self._thread
        if thread:
            thread.join(2)

    def lookup(self, query: str) -> list[Application]:
        if not self.updated or time.monotonic() - self.updated > 300:
            self.refresh()
        thread = self._thread
        if thread and not self.updated:
            thread.join(20)
        return match_apps(query, list(self.apps.values()))

    def trusted(self, ident: str) -> bool:
        row = self.apps.get(ident)
        return bool(row and row.trusted)

    def change(self, action: str, value: str, aliases: str = "") -> None:
        with self.lock:
            if action == "add":
                p = executable(value)
                if not p:
                    raise ValueError(
                        "Choose a local desktop executable, not a script or installer."
                    )
                if str(p) not in self.custom:
                    self.custom.append(str(p))
            elif action == "folder":
                folder = local_path(value)
                if not folder or not folder.is_dir() or folder.parent == folder:
                    raise ValueError("Choose a local application folder.")
                if str(folder) not in self.folders:
                    self.folders.append(str(folder))
            elif action == "forget":
                self.folders.remove(value)
            elif action == "remove":
                self.custom.remove(value)
            elif action == "aliases" and value in self.apps:
                names = [x.strip() for x in aliases.split(",") if x.strip()]
                if any(len(x) > 80 or not key(x) for x in names) or len(names) > 20:
                    raise ValueError("Use up to 20 short names.")
                self.aliases[value] = names
            else:
                raise ValueError("Select a valid application.")
            self._save(
                self.prefs, dict(custom=self.custom, folders=self.folders, aliases=self.aliases)
            )
            self._revision += 1
            self.apps = {}
            self.updated = 0
            self.refresh()
