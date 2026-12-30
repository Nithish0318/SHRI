# SHRI Privacy & Security Guarantees

- **Startup Defaults:** Microphone starts muted (`microphone_muted=true`), screen monitoring starts off (`monitoring_mode="off"`), and paid cloud APIs are disabled (`paid_api_enabled=false`).
- **Local Runtime Data:** Settings and SQLite database live in `%LOCALAPPDATA%\SHRI`, never in the source repository.
- **Credential Storage:** API keys and OAuth tokens are stored exclusively in Windows Credential Manager via `keyring`, never in plaintext files, SQLite, or logs.
- **Screen Monitoring:**
  - `Off` & `Basic`: zero frame reads or OCR.
  - `Smart`: local-only change detection and OCR with 60s ephemeral text buffer, 10m fingerprint window, and 15m suggestion cooldown.
  - `Explain`: requires explicit payload preview and confirmation bound to the exact text and provider.
  - Password managers, auth/UAC prompts, financial, and private browsing windows are excluded (fail-closed).
- **Emergency Stop:** `Stop all` (`Ctrl+Alt+Shift+S`) immediately cancels active tokens, invalidates pending approvals, clears buffers, mutes the mic, and sets monitoring to `off`.
