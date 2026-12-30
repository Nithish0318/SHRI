# SHRI — Windows Desktop Assistant

Local-first Windows 11 desktop assistant built in Python (`>=3.11`, tested on Python 3.13 x64).

## Quick Start (PowerShell)

```powershell
.\scripts\setup.ps1
.\scripts\check.ps1
.\scripts\run.ps1
```

## Diagnostics

```powershell
.\.venv\Scripts\python.exe -m shri.doctor
```

## Runtime Data

All writable runtime data (`settings.json`, `shri.db`) is stored in `%LOCALAPPDATA%\SHRI`, outside the repository. Secrets are stored in Windows Credential Manager via `keyring`.
