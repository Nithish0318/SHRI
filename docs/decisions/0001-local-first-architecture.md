# ADR 0001: Local-First Unidirectional Architecture

- **Status:** Accepted
- **Context:** SHRI must run offline on Windows 11 with zero cloud credentials, and remain testable headlessly without Qt, Win32, or vendor SDKs.
- **Decision:** Enforce strict unidirectional dependencies (`core` → `application` → `adapters`/`ui` ← `bootstrap`) verified by AST tests (`tests/unit/test_architecture_boundaries.py`).
- **Consequences:** All adapters are replaceable behind `core/ports/` `Protocol` interfaces; optional SDKs are lazy-imported.
