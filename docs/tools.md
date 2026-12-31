# SHRI Tool Registration Guide

1. Define a `StrictToolArgs` subclass (`extra="forbid"`) in `shri/tools/`.
2. Assign a `RiskLevel` (`SAFE_READ`, `APPROVAL_REQUIRED`, or `BLOCKED`). Blocked categories (`payment`, `permanent_delete`, `credential_entry`, `privilege_elevation`, `external_send`) are rejected at registration.
3. Provide pure `preview(args)` and bounded `execute(args)` functions returning `(ActionStatus, evidence, summary)`.
4. Register the `ToolSpec` once in `shri/bootstrap.py`.
5. Test approval, denial, target change, expiry, duplicate `request_id`, and timeout-unknown behavior.

## Windows application and desktop tools

Open **Settings → Application Manager → Manage apps** in Studio. Classic has an Application Manager button. Search by name, publisher or alias. Select a row to review the target, shortcut and trust status. Use **Edit aliases** for comma-separated voice names. **Add application** opens a local executable picker and asks whether to trust the selected executable for future silent launches. **Remove custom app** removes only that registration. Apps still installed via Windows remain discoverable. **App folders** controls extra discovery roots independently of file-search permissions.

SHRI scans in the background on startup and every five minutes. **Refresh index** starts another scan. The local inventory and preferences live in the SHRI runtime directory as `applications.json` and `application-preferences.json`. Launch decisions use the live inventory. The inventory snapshot is never accepted as a source of executable commands. App Paths, installed-program registration metadata, package IDs, user and common Start menus, and both desktop locations are consulted. Shortcuts requiring command-line arguments, remote paths, scripts and installer targets are intentionally excluded.

Examples include `Excel open pannu`, `switch to Excel`, `minimize Calculator`, `show desktop`, `open D drive`, `open Documents`, `search files for invoice`, `active window` and `focus field Search applications in Application Manager`. For ambiguous names, answer with a listed number within one minute using the same input channel. Window focus and launch verification use process paths or packaged application identities. A background-only app can return an unverified result.

The launch tool accepts resolved identifiers only. Model-proposed names go through local matching and the permission broker. No launch arguments or elevation verbs are exposed. Trusted apps run on explicit requests. Other executables require approval. UI Automation can focus a named control but cannot type, submit, transfer funds or edit accounting entries. Existing blocked operations remain blocked. Any future accounting mutation adapter must use the high-risk one-time approval policy and validate the specific target and change.
