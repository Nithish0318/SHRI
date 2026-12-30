# ADR 0003: Scoped Monitoring, Generation Counter & Ephemeral Buffer

- **Status:** Accepted
- **Context:** Screen monitoring must never leak sensitive windows, persist raw screen content, or deliver stale OCR/explain results after a window switch or stop.
- **Decision:** `ScopeGuard` owns a monotonic `generation` counter incremented on start, pause, lock, or stop; `EphemeralScreenBuffer` expires text after 60s and clears immediately on stop/scope loss; `ErrorOccurrenceTracker` requires disappear+return before counting a repeat.
- **Consequences:** Verified across M01–M12 with zero canary leaks to logs, temp files, or SQLite.
