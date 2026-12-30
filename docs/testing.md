# SHRI Testing Guide

- **Headless Unit & Integration Suite (CI-safe, no network, no hardware):**
  ```powershell
  .\scripts\check.ps1
  ```
  Runs `ruff format --check`, `ruff check`, `mypy`, and `pytest -q -m "not live and not windows_device"`.
- **Diagnostics & Smoke Checks:**
  ```powershell
  .\.venv\Scripts\python.exe -m shri.doctor
  .\.venv\Scripts\python.exe -m shri --smoke
  .\.venv\Scripts\python.exe -m shri --gui-smoke
  ```
- **Hardware & Live Suites (require explicit authorization):**
  - `pytest -m windows_device` (interactive Windows desktop, microphone, WGC/MSS capture, Windows OCR).
  - `pytest -m live` (live Gemini/OpenAI/Ollama endpoints).
