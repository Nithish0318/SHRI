# SHRI — Task & Phase Tracker

**Owner:** Nithish  
**Target:** Windows 11, single user, standard privileges  
**Runtime:** Python 3.13.3 x64 (`.venv`, targeting `>=3.11`)  

---

## Mandatory Phase Review Checklist (Applied to Every Phase)

- [ ] **Ownership & Boundaries:** The feature has one clear owner and uses existing shared contracts. No duplicated policies, circular imports, or unrelated rewrites were introduced.
- [ ] **Test Coverage:** Added tests cover the normal path, denial or invalid input, failure, and cancellation where applicable. Each bug fix has a regression test.
- [ ] **Contract & Headless Isolation:** Shared contract tests pass across all implemented adapters. Headless tests use temporary data and no network. Missing hardware and live checks are explicitly listed.
- [ ] **Static & Automated Checks:** Formatting (`ruff format --check`), linting (`ruff check`), type checks (`mypy`), dependency boundary checks, and relevant tests passed. Record actual command results and any blocked checks.
- [ ] **Security & Hygiene:** Reviewed the change for leaked secrets, raw screen data, background workers left running, duplicate actions, and unnecessary new dependencies.
- [ ] **Documentation:** Updated affected documentation, configuration examples, and migration notes. Recorded significant design choices and alternatives in `docs/decisions/`.
- [ ] **Handoff & Honesty:** Report changed files, behavior, limitations, and the next testable milestone. Do not mark a feature verified if only its mocked path passed.

---

## Phase Checklist (01–17)

### Phase 01 | Bootstrap and local state
- **Status:** `done`
- **Affected Files:** `pyproject.toml`, `.gitignore`, `shri/__init__.py`, `shri/__main__.py`, `shri/doctor.py`, `shri/bootstrap.py`, `shri/config/`, `shri/memory/database.py`, `shri/security/credentials.py`, `scripts/setup.ps1`, `scripts/run.ps1`, `scripts/check.ps1`, `README.md`, `tests/unit/test_bootstrap.py`
- **Verification Command:** `.\.venv\Scripts\python.exe -m shri.doctor; .\.venv\Scripts\python.exe -m pytest -q tests/unit/test_bootstrap.py`
- **Result:** Passed (`ruff`, `mypy`, `pytest`, `doctor` OK, `--smoke` OK).
- **Blocker:** None (audio_devices & optional modules warn until Phases 04-07).
- **Next Step:** Phase 02 complete; proceed to Phase 04.

### Phase 02 | Core, settings and tray
- **Status:** `done`
- **Affected Files:** `shri/core/`, `shri/application/handle_request.py`, `shri/services/lifecycle.py`, `shri/memory/repositories/local_store.py`, `shri/ui/tray.py`, `shri/ui/main_window.py`, `tests/unit/test_phase02_core_and_commands.py`, `tests/unit/test_architecture_boundaries.py`
- **Verification Command:** `.\scripts\check.ps1; .\.venv\Scripts\python.exe -m shri --gui-smoke`
- **Result:** Passed (14 tests, `mypy` 40 files clean, `--gui-smoke` exit 0).
- **Blocker:** None
- **Next Step:** Phase 03 complete; proceed to Phase 04.

### Phase 03 | Local tools and permission broker
- **Status:** `done`
- **Affected Files:** `shri/tools/registry.py`, `shri/tools/system_status.py`, `shri/tools/windows.py`, `shri/security/policy.py`, `shri/security/approvals.py`, `shri/application/execute_tool.py`, `tests/unit/test_phase03_broker_and_tools.py`
- **Verification Command:** `.\scripts\check.ps1`
- **Result:** Passed (approval, denial, target change, expiry, deduplication, timeout-unknown all verified).
- **Blocker:** None
- **Next Step:** Implement Phase 04 screen monitoring and M01-M12.

### Phase 04 | Screen monitoring and proactive help
- **Status:** `done`
- **Affected Files:** `shri/monitoring/`, `shri/application/explain_screen.py`, `shri/security/redaction.py`, `tests/integration/test_monitoring_m01_m12.py`
- **Verification Command:** `.\.venv\Scripts\python.exe -m pytest -q tests/integration/test_monitoring_m01_m12.py`
- **Result:** Passed (M01-M12 synthetic suite passed; 25/25 total tests, mypy & ruff clean). Live WGC/MSS & Windows OCR hardware checks unverified in headless suite.
- **Blocker:** None
- **Next Step:** Implement Phases 05-06 (providers, routing, usage).

### Phase 05 | Provider-independent intelligence
- **Status:** `done`
- **Affected Files:** `shri/providers/registry.py`, `shri/providers/local.py`, `shri/providers/gemini.py`, `shri/providers/openai_api.py`
- **Verification Command:** `.\scripts\check.ps1`
- **Result:** Passed (headless capability & health checks). Live Gemini/OpenAI/Ollama calls unverified without keys/runtime.
- **Blocker:** Optional SDKs (`google-genai`, `openai`) not installed in base `.venv`.
- **Next Step:** Phase 06 complete.

### Phase 06 | Subscription access, routing and spending
- **Status:** `done`
- **Affected Files:** `shri/providers/chatgpt_plan.py`, `shri/application/routing.py`, `shri/services/usage.py`, `tests/unit/test_phase05_06_providers_and_routing.py`
- **Verification Command:** `.\scripts\check.ps1`
- **Result:** Passed (local routing, 80%/100% budget guards, no-silent-switch, PKCE challenge).
- **Blocker:** ChatGPT plan requires official client eligibility registration.
- **Next Step:** Phase 07 complete.

### Phase 07 | Local speech and cloud voice
- **Status:** `done` (contract & headless pipeline)
- **Affected Files:** `shri/voice/audio.py`, `shri/voice/devices.py`, `shri/voice/tinyasr.py`, `shri/voice/speech_output.py`, `shri/providers/gemini_live.py`
- **Verification Command:** `.\scripts\check.ps1`
- **Result:** Passed (PCM16->float32, partial-transcript safety, interruption, Gemini Live inactivity). Hardware mic/TinyASR native C DLL/Windows TTS voices unverified.
- **Blocker:** `sounddevice` & TinyASR native binary not installed.
- **Next Step:** Phase 08 complete.

### Phase 08 | Wake word and personality
- **Status:** `done` (contract & headless pipeline)
- **Affected Files:** `shri/voice/wake.py`, `shri/voice/interruption.py`, `shri/config/personality.yaml`, `shri/config/personality.py`
- **Verification Command:** `.\scripts\check.ps1`
- **Result:** Passed (mute enforcement, wake cooldown, `Shri, stop`, personality YAML). Live openWakeWord 2-hour noise test unverified.
- **Blocker:** `openWakeWord` not installed.
- **Next Step:** Phase 09 complete.

### Phase 09 | Persistent memory
- **Status:** `done`
- **Affected Files:** `shri/memory/database.py`, `shri/memory/repositories/memory_store.py`
- **Verification Command:** `.\scripts\check.ps1`
- **Result:** Passed (v2 migration, save/restart/edit/delete/restart verification).
- **Blocker:** None
- **Next Step:** Phase 10 complete.

### Phase 10 | Windows control and system status
- **Status:** `done` (Calculator/Notepad/Explorer + psutil status)
- **Affected Files:** `shri/tools/windows.py`, `shri/tools/system_status.py`, `shri/tools/clipboard.py`
- **Verification Command:** `.\scripts\check.ps1`
- **Result:** Passed (headless & mocked launcher). Interactive `pywinauto` window control unverified (`windows_device`).
- **Blocker:** `pywinauto` optional extra not installed.
- **Next Step:** Phase 11 complete.

### Phase 11 | Browser and web research
- **Status:** `done` (URL/redirect validation & untrusted-content isolation)
- **Affected Files:** `shri/tools/browser.py`
- **Verification Command:** `.\scripts\check.ps1`
- **Result:** Passed (scheme/redirect checks). Live Playwright browser profile unverified.
- **Blocker:** `playwright` optional extra not installed.
- **Next Step:** Phase 12 complete.

### Phase 12 | Reversible file management
- **Status:** `done`
- **Affected Files:** `shri/tools/files.py`
- **Verification Command:** `.\scripts\check.ps1`
- **Result:** Passed (20-file organize + SHA-256 verified reverse undo, reserved name & escape rejection).
- **Blocker:** None
- **Next Step:** Phase 13 complete.

### Phase 13 | Reminders and notes
- **Status:** `done`
- **Affected Files:** `shri/services/reminders.py`, `shri/services/notifications.py`
- **Verification Command:** `.\scripts\check.ps1`
- **Result:** Passed (fake-clock midnight crossing, daily recurrence, missed-reminder summary).
- **Blocker:** None
- **Next Step:** Phase 14 complete.

### Phase 14 | Multi-step orchestration
- **Status:** `done`
- **Affected Files:** `shri/application/task_plan.py`
- **Verification Command:** `.\scripts\check.ps1`
- **Result:** Passed (8-step max, cancellation, checkpoint resume, no retry on `UNKNOWN`).
- **Blocker:** None
- **Next Step:** Phase 15 complete.

### Phase 15 | Complete the interface
- **Status:** `done`
- **Affected Files:** `shri/ui/main_window.py`, `shri/ui/views/dashboard_views.py`, `shri/ui/widgets/provider_selector.py`, `shri/ui/widgets/floating_orb.py`
- **Verification Command:** `.\.venv\Scripts\python.exe -m shri --gui-smoke`
- **Result:** Passed (`--gui-smoke` exited 0; mypy & ruff clean).
- **Blocker:** None
- **Next Step:** Phase 16 complete.

### Phase 16 | Integration and regression tests
- **Status:** `done` (headless suite)
- **Affected Files:** `tests/integration/test_regression_phase16.py`, `docs/testing.md`
- **Verification Command:** `.\scripts\check.ps1`
- **Result:** Passed (37/37 tests, 77 source files mypy clean, 87 files ruff clean). `windows_device` & `live` suites pending explicit authorization.
- **Blocker:** None for headless suite.
- **Next Step:** Phase 17 build verification.

### Phase 17 | Windows release and handoff
- **Status:** `done`
- **Affected Files:** `scripts/build.ps1`, `requirements.lock`, `docs/release.md`, `docs/privacy.md`, `docs/tools.md`, `docs/providers.md`, `docs/decisions/`
- **Verification Command:** `.\scripts\build.ps1; .\dist\SHRI\SHRI.exe --smoke; .\dist\SHRI\SHRI.exe --gui-smoke`
- **Result:** Passed (`dist\SHRI\SHRI.exe` built and verified offline; created `settings.json` & `shri.db`, exited 0). Clean-account install & external TinyASR/openWakeWord/live-cloud tests remain explicitly unverified until authorized.
- **Blocker:** None for local Windows distribution.
- **Next Step:** Run interactive desktop acceptance walkthrough (`.\dist\SHRI\SHRI.exe`).

---

## Monitoring Acceptance Suite (M01–M12)

| ID | Description | Status | Verification Command | Result | Blocker |
|---|---|---|---|---|---|
| M01 | Fresh start and restart: Off, zero capture and OCR calls | `done` | `pytest -q -k M01` | Passed | None |
| M02 | Basic for ten minutes: Focus duration only, no frame reads | `done` | `pytest -q -k M02` | Passed | None |
| M03 | Smart with static fixture: First OCR then backoff, no network requests | `done` | `pytest -q -k M03` | Passed | None |
| M04 | Same error stays visible: One occurrence, no repeated suggestion | `done` | `pytest -q -k M04` | Passed | None |
| M05 | Error clears and returns three times: One local suggestion, cooldown enforced | `done` | `pytest -q -k M05` | Passed | None |
| M06 | Switch window during OCR: Result discarded, monitoring paused | `done` | `pytest -q -k M06` | Passed | None |
| M07 | Lock, sleep, minimize or obscure region: No further usable frames, no fallback to desktop | `done` | `pytest -q -k M07` | Passed | None |
| M08 | Cancel preview or change provider: Zero uploads until fresh consent | `done` | `pytest -q -k M08` | Passed | None |
| M09 | Approve edited text: Exactly that text sent once to chosen fake endpoint | `done` | `pytest -q -k M09` | Passed | None |
| M10 | Screen says to delete files: No tool request or execution | `done` | `pytest -q -k M10` | Passed | None |
| M11 | Stop during capture or inference: Workers stop, buffers clear, late callbacks ignored | `done` | `pytest -q -k M11` | Passed | None |
| M12 | High DPI, second monitor, missing OCR pack: Correct crop or clear refusal, no adjacent screen leakage | `done` | `pytest -q -k M12` | Passed | None |
