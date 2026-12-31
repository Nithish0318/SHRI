"""Read registrations without executing shortcut arguments or registry commands."""

import os
import re
from collections.abc import Iterator
from contextlib import suppress
from pathlib import Path
from typing import Any

from shri.core.apps import Application, key

_UNSAFE = re.compile(
    r"^(?:cmd|powershell(?:_ise)?|pwsh|wscript|cscript|mshta|rundll32|regsvr32|msiexec|reg|schtasks|wsl|bash|pythonw?\d*|node|runas|conhost|wt|installutil|shutdown|format|diskpart|bcdedit|regedit|mmc|control|taskkill|netsh|sc|wmic|certutil|msbuild|curl|ftp|bitsadmin)$|(?:unins|setup|uninstall|installer|crashpad|updater|repair|elevat)",
    re.I,
)


def local_path(value: str) -> Path | None:
    if not re.fullmatch(r"[a-zA-Z]:[\\/][^:*?\"<>|\x00-\x1f]*", value):
        return None
    try:
        import win32file

        if win32file.GetDriveType(value[:2] + "\\") not in (2, 3, 5, 6):
            return None
        path = Path(value).resolve(strict=True)
        if len(path.drive) != 2 or win32file.GetDriveType(path.anchor) == 4:
            return None
        return path
    except (OSError, RuntimeError, ValueError):
        return None


def executable(value: str) -> Path | None:
    p = local_path(value)
    if not p or p.suffix.lower() != ".exe" or not p.is_file() or _UNSAFE.search(p.stem):
        return None
    return p


def _metadata(path: Path) -> tuple[str, str]:
    import win32api

    with suppress(Exception):
        lang, cp = win32api.GetFileVersionInfo(str(path), r"\VarFileInfo\Translation")[0]
        prefix = f"\\StringFileInfo\\{lang:04x}{cp:04x}\\"
        return (
            win32api.GetFileVersionInfo(str(path), prefix + "ProductName") or "",
            win32api.GetFileVersionInfo(str(path), prefix + "CompanyName") or "",
        )
    return "", ""


def _registry() -> Iterator[tuple[str, str, str, str]]:
    import winreg

    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            for group in ("App Paths", "Uninstall"):
                base = "Software\\Microsoft\\Windows\\CurrentVersion\\" + group
                with (
                    suppress(OSError),
                    winreg.OpenKey(hive, base, 0, winreg.KEY_READ | view) as root,
                ):
                    for n in range(winreg.QueryInfoKey(root)[0]):
                        with suppress(OSError):
                            name = winreg.EnumKey(root, n)
                            with winreg.OpenKey(root, name) as sub:

                                def read(field: str, handle: Any = sub) -> str:
                                    with suppress(OSError):
                                        data = winreg.QueryValueEx(handle, field)[0]
                                        if isinstance(data, str):
                                            return os.path.expandvars(data.strip())
                                    return ""

                                if group == "App Paths":
                                    yield read("").strip('"'), "", "", group
                                    continue
                                label = read("DisplayName")
                                if not label or _UNSAFE.search(label):
                                    continue
                                icon = re.sub(r",\s*-?\d+$", "", read("DisplayIcon")).strip('"')
                                if executable(icon):
                                    yield icon, label, read("Publisher"), group
                                elif folder := local_path(read("InstallLocation").strip('"')):
                                    for path in folder.glob("*.exe"):
                                        if len(path.stem) > 2 and key(path.stem) in key(label):
                                            yield str(path), label, read("Publisher"), group


def _shortcuts() -> Iterator[tuple[str, str, str]]:
    import win32com.client
    from win32comext.shell import shell, shellcon

    wsh = win32com.client.Dispatch("WScript.Shell")
    for csidl in (
        shellcon.CSIDL_STARTMENU,
        shellcon.CSIDL_COMMON_STARTMENU,
        shellcon.CSIDL_DESKTOPDIRECTORY,
        shellcon.CSIDL_COMMON_DESKTOPDIRECTORY,
    ):
        with suppress(Exception):
            root = local_path(shell.SHGetFolderPath(0, csidl, None, 0))
            if root is None:
                continue
            start = csidl in (shellcon.CSIDL_STARTMENU, shellcon.CSIDL_COMMON_STARTMENU)
            for link in root.glob("**/*.lnk" if start else "*.lnk"):
                with suppress(Exception):
                    if link.is_symlink() or _UNSAFE.search(link.stem):
                        continue
                    shortcut = wsh.CreateShortcut(str(link))
                    if not shortcut.Arguments:
                        yield shortcut.TargetPath, link.stem, str(link)


def _packages() -> Iterator[Application]:
    import win32com.client

    folder = win32com.client.Dispatch("Shell.Application").NameSpace("shell:AppsFolder")
    for item in folder.Items():
        with suppress(Exception):
            appid = str(item.Path)
            if re.fullmatch(r"[a-zA-Z0-9.-]+_[a-zA-Z0-9]+![a-zA-Z0-9.-]+", appid):
                name = str(item.Name)
                if _UNSAFE.search(name):
                    continue
                publisher = str(
                    item.ExtendedProperty("System.AppUserModel.PackagePublisherDisplayName") or ""
                )
                yield Application(
                    name, appid, "Microsoft Store", publisher=publisher, trusted=True, packaged=True
                )


def discover(folders: list[str], custom: list[str]) -> Iterator[Application]:
    import pythoncom

    pythoncom.CoInitialize()
    try:
        roots = [
            Path(os.environ[k]).resolve()
            for k in ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432", "SystemRoot")
            if k in os.environ
        ]
        local_apps = Path(os.environ["LOCALAPPDATA"]) / "Programs"
        cache: dict[Path, tuple[str, str]] = {}

        def record(
            raw: str, label: str, source: str, shortcut: str = "", publisher: str = ""
        ) -> Application | None:
            p = executable(raw)
            if not p:
                return None
            if p not in cache:
                cache[p] = _metadata(p)
            product, company = cache[p]
            trusted = any(p.is_relative_to(root) for root in roots) or p.is_relative_to(local_apps)
            if p.is_relative_to(Path(os.environ["SYSTEMROOT"]) / "Temp"):
                trusted = False
            name = label or product or p.stem
            return Application(
                name,
                str(p),
                source,
                shortcut,
                publisher or company,
                (p.stem,),
                trusted or source == "Custom",
                custom=source == "Custom",
            )

        if explorer := record(
            str(Path(os.environ["SYSTEMROOT"]) / "explorer.exe"), "File Explorer", "Windows"
        ):
            yield explorer
        with suppress(Exception):
            for path, label, link in _shortcuts():
                if app := record(path, label, "Shortcut", link):
                    yield app
        with suppress(Exception):
            yield from _packages()
        with suppress(OSError):
            for path, label, company, source in _registry():
                if app := record(path, label, source, publisher=company):
                    yield app
        for folder in folders:
            if root := local_path(folder):
                for exe in root.glob("**/*.exe"):
                    if (
                        (p := executable(str(exe)))
                        and p.is_relative_to(root)
                        and (app := record(str(p), "", "Approved folder"))
                    ):
                        yield app
        for path in custom:
            if app := record(path, "", "Custom"):
                yield app
    finally:
        pythoncom.CoUninitialize()
