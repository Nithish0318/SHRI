# SHRI reliability and desktop upgrade

## Build and first use

Source launch uses `.venv\Scripts\python.exe -m shri --studio-ui`. The React production build is loaded from `frontend/dist`. Existing installations and settings are retained. The first interactive start offers access configuration. Closing that first dialog leaves capabilities off. Use Settings → Access and models to change mode, grants and roots. Reset clears the selection and approved roots when saved. Selecting a microphone grant does not start recording.

The custom model URL and identifier remain in Studio. Use the native Custom model tab for display name, protocol, key and synthetic connection test. A key belongs to the exact normalized endpoint including protocol path. Enter it there or explicitly choose to bind a previous unscoped key after checking the destination. No automatic legacy-key forwarding. Connection testing sends four synthetic requests to the chosen service and may incur its normal charges. Reopen Screen review after verifying a new vision model. That tab sends a reviewed, single display image and question to the chosen capable model only when Send is clicked. Use a clean screen. Pixel content is not automatically redacted.

## Findings and changes

- The foreground worker survived the caller's timeout. A queued future could begin after cancellation. Request checks also raced with other callers. Serialized request IDs, active-operation tracking, future cancellation, pre-start deadlines, generation checks and cooperative checkpoints now stop pending work. Interrupted work that had started can have an unknown result. The broker records it. Inspect before retrying. Already delivered OS input, remote requests and third-party native calls cannot be rolled back by a Python cancellation token.
- Workflow argument filtering previously accepted containers and unrecognized secret names. New saves require declared parameter references and structured step metadata. Keep labels free of private information. Existing databases were not rewritten. Version tests now check the intended error code, message, disabled workflow and unchanged approval count. Edits that would be redacted cause a new review before transmission.
- The initial frontend state previously looked ready with no backend. Rendering now waits for a real channel and snapshot. The failure view offers reconnect. Preview requires an explicit loopback HTTP preview query. The production Qt page restricts navigation to its entry point. The original intermittent failure was not reproducible on demand.
- A submitted action and the model's summary could both incorrectly mark tasks complete. Dispatch alone now produces a pending or unknown result. Raw key presses, ordinary browser launches and clicks may remain pending. A verified key event cannot prove a business outcome. Structured navigation checks accessibility state, scroll position, or readback. The router preserves the last observed result, limits attempts and elapsed budget, and blocks repeated mutations. The action loop can use an approved image on its first step. It does not continuously upload the desktop.
- The application registry, voice pipeline, SQLite repositories, risk broker, native Windows APIs, UIA, OCR fallback and Playwright session were reused. Local parsing precedes cloud routing. Discovery uses the existing in-memory index and periodic refresh. Accessibility lookup is scoped to one visible window. Stored context expires. No fixed application-specific coordinates were introduced.

## Policy and providers

The desktop wizard persists ten capability grants and the selected mode in the runtime access profile. Approved roots remain in settings. The same access policy is checked by authorization and again at execution. Standard mode retains scoped approvals. Trusted Desktop permits explicit routine navigation subject to grants, control role, target uniqueness and contextual checks. Read Only blocks tool mutations. Ambiguous or sensitive navigation stops. Raw keyboard, mouse and invoke operations require one-use approval in configured sessions. Consequential actions remain blocked or require confirmation. A high-risk approval cannot become a permanent grant. Windows privilege boundaries are unchanged.

For a ledger, the local UI path requires a unique exposed control. A validated accounting draft needs the explicit form `ledger details NAME | COMPANY | GROUP | AMOUNT | Dr` or Cr in the current application context. A save uses the Tally adapter, a short-lived draft and a separate final approval. Missing details never default to a posting. The configured Tally XML integration and active-company checks still apply. This is not general accounting automation.

Provider routes include local commands, Ollama text, ChatGPT Plan, OpenAI API, Gemini, and custom OpenAI-compatible Chat Completions or Responses. Existing paid-mode gates remain in place. No billing switch was made. Tools require a capable adapter. A compatible local custom endpoint can supply planning. The generic Ollama and Gemini Live adapters do not gain unverified function calling. Custom capabilities are checked per endpoint, protocol and model using text, SSE, a synthetic function and a synthetic image. SSE responses are parsed after transport buffering. Cloud sharing of inspected controls is separately reviewed. Sensitive data detection is heuristic. The screen review UI deliberately runs without action tools.

## Measured checks

Single desktop runs, not percentiles. Times include existing-window detection and any cold discovery or startup cost.

| Operation | Observed time | Evidence |
|---|---:|---|
| Calculator | 5460 ms | Matching visible window or focus |
| Notepad | 3576 ms | Matching visible window or focus |
| Chrome | 26 ms | Matching visible window or focus |
| Tally launch | 4834 ms | Matching window |
| Tally repeat | 36 ms | Existing window |
| Switch to Calculator | 20 ms | Foreground |
| Enter Notes as Alpha | 359 ms | UIA value readback |
| Continue | 335 ms | Synthetic navigation control changed |
| Scroll | 429 ms | Scroll state and fixture callback |
| Options menu | 254 ms | Expanded state and menu event |

Application startup and discovery dominated warm focus latency. The disposable Qt fixture verified selection and replacement from Alpha to Beta. Ctrl+A remained pending until replacement could be observed. YouTube search and playback were exercised with a nonmusic video, using time progression and a paused-state check. No real accounting records were touched. Tally launch and refocus were tested, not its live Continue, ledger or financial screens.

The local HTTP fixture exercised an actual loopback connection, capability tests, endpoint separation and Responses parsing. Production provider accounts, external billing, cloud screenshots, multi-monitor scaling, human microphone speech, physical echo cancellation, real speaker barge-in and long-duration soak behavior were not validated. Voice tests used synthetic input, including one real capture stream with ambient audio discarded. The automated ten-turn test uses doubles and checks silent actions, conversational speech and recovery. The female voice preference remained in place.

## Quality checks

- Python suite passed 133 tests. Ruff passed. Mypy reported no issues across 113 source files.
- Frontend passed 5 tests, ESLint, TypeScript and Vite production build. Vite warns about the Qt resource script, which Qt supplies at runtime. jsdom emits Three.js element and localStorage warnings.
- Live Qt verified first launch, Trusted Desktop persistence, reset to Standard, the production composer and WebChannel, SIGINT exit and classic restart. The UI implementation document was found under `assets` during final verification. The other architecture and task documents were inspected earlier.
- Reproduce the opt-in Windows checks with `.venv\Scripts\python.exe -m scripts.check_windows --controls` or `--live` for actual applications and video. Use an interactive test desktop. The fixture does not create accounting records.

## Ten-turn voice run

One actual Windows input stream was opened once. Its ambient chunks were dropped, and local SAPI speech was supplied as PCM to the queue. TinyASR recognized all ten turns, with exactly one transcript event per turn and the same stream still listening after each. Chrome, Calculator and Notepad used real app resolution. YouTube open and search returned pending dispatch. The first video played and paused through the controlled player. The volume check operated on that player only. Python used a local fixture reply and time used the local clock. Exactly two speech requests were observed. No human speech or subjective assessment of output quality was performed. A repeatable version of the harness is available as `.venv\Scripts\python.exe -m scripts.check_voice_session --live`.

## Active desktop session

At the user's request the previous workspace process exited via its own tray Quit action with exit code 0. The refreshed desktop process was launched with the project virtual environment and --studio-ui. Its permission window was responsive. No new capability grants were selected on the user's behalf. The separately tested production bundle used index-DFXDZwb8.js. The old executable under dist/SHRI was left unchanged.

## Windows build

The running workspace instance reached the SHRI main window and remained responsive after packaging. The separate PyInstaller build is [dist/upgrade/SHRI/SHRI.exe](dist/upgrade/SHRI/SHRI.exe). Keep its adjacent _internal directory. PyInstaller warned about an optional QML asset downloader and a deployment helper. The executable passed an isolated Studio GUI smoke start and exit with code 0. The bundled index.html and main JavaScript hashes matched the tested frontend build. This smoke does not validate every packaged provider or device. The workspace process was left running.

## Modified files

- [frontend/src/bridge/contracts.ts](frontend/src/bridge/contracts.ts)
- [frontend/src/bridge/transport.ts](frontend/src/bridge/transport.ts)
- [frontend/src/panels/SettingsPanel.tsx](frontend/src/panels/SettingsPanel.tsx)
- [frontend/src/state/useStudioStore.tsx](frontend/src/state/useStudioStore.tsx)
- [frontend/tests/studio.test.tsx](frontend/tests/studio.test.tsx)
- [shri/__main__.py](shri/__main__.py)
- [shri/application/execute_tool.py](shri/application/execute_tool.py)
- [shri/application/explain_screen.py](shri/application/explain_screen.py)
- [shri/application/handle_request.py](shri/application/handle_request.py)
- [shri/application/routing.py](shri/application/routing.py)
- [shri/application/task_plan.py](shri/application/task_plan.py)
- [shri/bootstrap.py](shri/bootstrap.py)
- [shri/config/settings.py](shri/config/settings.py)
- [shri/core/cancellation.py](shri/core/cancellation.py)
- [shri/core/response.py](shri/core/response.py)
- [shri/integrations/draft.py](shri/integrations/draft.py)
- [shri/integrations/spreadsheet.py](shri/integrations/spreadsheet.py)
- [shri/integrations/tally.py](shri/integrations/tally.py)
- [shri/providers/custom.py](shri/providers/custom.py)
- [shri/providers/gemini.py](shri/providers/gemini.py)
- [shri/providers/openai_api.py](shri/providers/openai_api.py)
- [shri/security/credentials.py](shri/security/credentials.py)
- [shri/security/permission_manager.py](shri/security/permission_manager.py)
- [shri/security/policy.py](shri/security/policy.py)
- [shri/services/lifecycle.py](shri/services/lifecycle.py)
- [shri/tools/desktop.py](shri/tools/desktop.py)
- [shri/tools/files.py](shri/tools/files.py)
- [shri/tools/win_ocr.py](shri/tools/win_ocr.py)
- [shri/tools/windows.py](shri/tools/windows.py)
- [shri/tools/youtube.py](shri/tools/youtube.py)
- [shri/ui/main_window.py](shri/ui/main_window.py)
- [shri/ui/studio/bridge.py](shri/ui/studio/bridge.py)
- [shri/ui/studio/host.py](shri/ui/studio/host.py)
- [shri/ui/studio/presenter.py](shri/ui/studio/presenter.py)
- [shri/voice/interruption.py](shri/voice/interruption.py)
- [shri/voice/tinyasr.py](shri/voice/tinyasr.py)
- [shri/voice/tts_registry.py](shri/voice/tts_registry.py)
- [shri/voice/wake.py](shri/voice/wake.py)
- [shri/voice/worker.py](shri/voice/worker.py)
- [shri/workflows/store.py](shri/workflows/store.py)
- [tests/acceptance/test_a01_to_a20.py](tests/acceptance/test_a01_to_a20.py)
- [tests/unit/test_custom_provider.py](tests/unit/test_custom_provider.py)
- [tests/unit/test_desktop_agent_loop.py](tests/unit/test_desktop_agent_loop.py)
- [tests/unit/test_permission_manager.py](tests/unit/test_permission_manager.py)
- [tests/unit/test_phase02_core_and_commands.py](tests/unit/test_phase02_core_and_commands.py)
- [tests/unit/test_phase05_06_providers_and_routing.py](tests/unit/test_phase05_06_providers_and_routing.py)
- [tests/unit/test_tts_female_voice.py](tests/unit/test_tts_female_voice.py)
- [tests/unit/test_voice_pipeline.py](tests/unit/test_voice_pipeline.py)
- [scripts/check_voice_session.py](scripts/check_voice_session.py)
- [scripts/check_windows.py](scripts/check_windows.py)
- [shri/providers/probes.py](shri/providers/probes.py)
- [shri/security/access.py](shri/security/access.py)
- [shri/tools/navigation.py](shri/tools/navigation.py)
- [shri/ui/setup.py](shri/ui/setup.py)
- [shri/ui/vision.py](shri/ui/vision.py)
- [tests/unit/test_upgrade.py](tests/unit/test_upgrade.py)
