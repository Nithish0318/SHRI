# SHRI Tool Registration Guide

1. Define a `StrictToolArgs` subclass (`extra="forbid"`) in `shri/tools/`.
2. Assign a `RiskLevel` (`SAFE_READ`, `APPROVAL_REQUIRED`, or `BLOCKED`). Blocked categories (`payment`, `permanent_delete`, `credential_entry`, `privilege_elevation`, `external_send`) are rejected at registration.
3. Provide pure `preview(args)` and bounded `execute(args)` functions returning `(ActionStatus, evidence, summary)`.
4. Register the `ToolSpec` once in `shri/bootstrap.py`.
5. Test approval, denial, target change, expiry, duplicate `request_id`, and timeout-unknown behavior.
