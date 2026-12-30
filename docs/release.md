# SHRI Windows Release & Recovery Guide

## Build One-Folder Distribution
```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[release]"
.\scripts\build.ps1
```
Output is written to `dist\SHRI\SHRI.exe`.

## First-Run Setup
1. Launch `SHRI.exe`. Verify mic is muted, monitoring is `off`, and `local_commands` is active.
2. Type `open calculator` or `Calculator open pannu` to test approval/cancel flow.

## Safe Exit, Backup & Uninstall
- **Safe Exit:** Right-click the system tray icon -> `Quit` (closing the window hides to tray).
- **Backup:** Copy `%LOCALAPPDATA%\SHRI\shri.db` and `%LOCALAPPDATA%\SHRI\settings.json`.
- **Rollback:** Restore the backed-up `shri.db` and `settings.json` while SHRI is stopped.
- **Uninstall:** Quit SHRI, delete the `dist\SHRI` folder, and optionally remove `%LOCALAPPDATA%\SHRI` and Windows Credential Manager entries under `SHRI.DesktopAssistant`.
