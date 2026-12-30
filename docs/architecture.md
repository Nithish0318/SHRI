# SHRI Architecture & Decisions

## 1. System Overview

SHRI is a single-user, local-first Windows 11 desktop assistant written in Python. It operates offline for routine tasks, notes, reminders, and local window/system control, and requires explicit user consent before invoking cloud intelligence or sharing screen content.

## 2. Environment & Toolchain Decisions

- **Python Interpreter:** `Python 3.13.3` x64 (`C:\Python313\python.exe`) is installed on the host machine (Python 3.11 is not installed). The project virtual environment `.venv` uses Python 3.13.3 x64.
- **Compatibility Target:** `pyproject.toml` declares `requires-python = ">=3.11"`, with Ruff (`target-version = "py311"`) and mypy (`python_version = "3.11"`) configured for Python 3.11 compatibility per specification.
- **Local Runtime Data:** Stored under `%LOCALAPPDATA%\SHRI` (databases, logs, user settings). Never stored inside the source tree.
- **Secrets:** Stored exclusively in Windows Credential Manager via `keyring`, never in JSON, SQLite, logs, or `TASKS.md`.

## 3. Dependency Direction & Layer Ownership

Strict unidirectional dependency flow enforced by AST boundary tests (`tests/unit/test_architecture_boundaries.py`):

1. **`shri/core/`**: Pure domain types, `UserRequest`, `ProviderRequest`, `ActionResult`, assistant state machine (`AssistantState`), `EventBus`, `CancellationToken`, and `ports/` (`Protocol` interfaces). Imports **no** Qt, Win32, network, SQLite, or vendor SDKs.
2. **`shri/application/`**: Use cases (`handle_request`, `execute_tool`, `explain_screen`, `routing`, `task_plan`). Coordinates via injected `ports/` protocols. Imports no concrete UI, SQL, or vendor SDKs.
3. **`shri/security/`**: Permission broker, `ToolPolicy`, one-use expiring approvals, deduplication ledger, redaction, `keyring` credential vault, and sanitized audit logging.
4. **`shri/tools/`, `shri/monitoring/`, `shri/providers/`, `shri/voice/`, `shri/memory/`, `shri/services/`**: Adapters implementing `core/ports/` contracts for Windows, SQLite, PySide6/Win32, OCR, and AI providers.
5. **`shri/ui/`**: PySide6 main thread, system tray, views, presenters, reusable widgets, and design tokens. Communicates via Qt signals and forwards typed intents to `application/`.
6. **`shri/bootstrap.py`**: Single composition root that constructs adapters, wires dependencies via constructors, and shuts them down in reverse order.

## 4. Concurrency Model

- **Main Thread:** PySide6 event loop (never blocked by sleep, OCR, inference, or disk I/O).
- **Asyncio Worker:** Dedicated background thread running an `asyncio` event loop for I/O and provider streaming.
- **OCR / CPU Worker:** Bounded worker pool for frame diffing and OCR.
- **Foreground Executor:** Serialized single-worker executor for foreground Windows UI actions.
- **Frame Queue:** Capacity-1 queue replacing stale screen frames.
