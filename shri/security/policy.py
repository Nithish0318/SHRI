"""Centralized risk-based permission policy registry and argument-aware evaluation."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from urllib.parse import urlparse

BLOCKED_ACTION_CATEGORIES: frozenset[str] = frozenset(
    {
        "payment",
        "permanent_delete",
        "credential_entry",
        "privilege_elevation",
        "external_send",
    }
)

KNOWN_SAFE_DOMAINS: frozenset[str] = frozenset(
    {
        "google.com",
        "www.google.com",
        "youtube.com",
        "www.youtube.com",
        "youtu.be",
        "github.com",
        "www.github.com",
        "wikipedia.org",
        "en.wikipedia.org",
        "chatgpt.com",
        "mail.google.com",
        "docs.python.org",
        "developer.mozilla.org",
        "stackoverflow.com",
    }
)


class RiskLevel(StrEnum):
    """Three-tier risk classification plus policy-disabled actions."""

    LOW_RISK = "low_risk"
    MEDIUM_RISK = "medium_risk"
    HIGH_RISK = "high_risk"
    BLOCKED = "blocked"

    # Backwards-compatible aliases
    SAFE_READ = "low_risk"
    APPROVAL_REQUIRED = "medium_risk"


class PermissionDecision(StrEnum):
    """User permission choices for configurable and high-risk actions."""

    ALLOW_ONCE = "allow_once"
    ALLOW_SESSION = "allow_session"
    ALLOW_ALWAYS_SCOPE = "allow_always_scope"
    DENY = "deny"


class PermissionCategory(StrEnum):
    """Logical groupings for Settings > Privacy > Permissions."""

    APPS_AND_WEB = "apps_and_web"
    MEDIA_AND_AUDIO = "media_and_audio"
    SYSTEM_AND_WINDOWS = "system_and_windows"
    FILES_AND_STORAGE = "files_and_storage"
    CLIPBOARD_AND_SCREEN = "clipboard_and_screen"
    MEMORY_AND_NOTES = "memory_and_notes"
    COMMUNICATION_AND_EXTERNAL = "communication_and_external"
    SYSTEM_ADMIN_AND_POWER = "system_admin_and_power"


@dataclass(frozen=True, slots=True)
class PolicyEvaluation:
    """Result of evaluating a tool call's actual arguments, target, and side effects."""

    risk: RiskLevel
    scope_key: str
    reason: str
    disabled: bool = False


ArgumentEvaluator = Callable[[dict[str, object], str], PolicyEvaluation]


@dataclass(frozen=True, slots=True)
class ToolPolicyEntry:
    """Central policy definition for a registered tool or capability."""

    tool_id: str
    display_name: str
    description: str
    category: PermissionCategory
    default_risk: RiskLevel
    disabled_by_policy: bool = False
    evaluator: ArgumentEvaluator | None = None


def is_category_blocked(category: str) -> bool:
    """Return True if an action category is unconditionally disabled by policy."""
    return category.strip().lower() in BLOCKED_ACTION_CATEGORIES


def _evaluate_launch_app(args: dict[str, object], _target: str) -> PolicyEvaluation:
    app_id = str(args.get("app_id", "")).strip().lower()
    trusted = {"calculator", "notepad", "explorer", "chrome", "edge", "vscode", "settings"}
    if app_id in trusted:
        return PolicyEvaluation(
            risk=RiskLevel.LOW_RISK,
            scope_key=f"launch_app:{app_id}",
            reason=f"Open trusted installed application '{app_id}'.",
        )
    return PolicyEvaluation(
        risk=RiskLevel.HIGH_RISK,
        scope_key=f"launch_app:{app_id or 'unknown'}",
        reason=f"Untrusted or unknown application '{app_id}' requires confirmation.",
    )


def _evaluate_open_browser_url(args: dict[str, object], _target: str) -> PolicyEvaluation:
    raw_url = str(args.get("url", "")).strip()
    parsed = urlparse(raw_url)
    scheme = parsed.scheme.lower()
    host = parsed.netloc.lower().split(":")[0]
    if scheme not in {"http", "https"} or not host:
        return PolicyEvaluation(
            risk=RiskLevel.BLOCKED,
            scope_key="open_browser_url:invalid",
            reason=f"Blocked non-HTTP(S) URL scheme '{scheme}'.",
            disabled=True,
        )
    if host in KNOWN_SAFE_DOMAINS or any(host.endswith(f".{d}") for d in KNOWN_SAFE_DOMAINS):
        return PolicyEvaluation(
            risk=RiskLevel.LOW_RISK,
            scope_key=f"open_browser_url:{host}",
            reason=f"Open known safe website '{host}'.",
        )
    return PolicyEvaluation(
        risk=RiskLevel.MEDIUM_RISK,
        scope_key=f"open_browser_url:{host}",
        reason=f"Open external website '{host}'.",
    )


def _evaluate_window_control(args: dict[str, object], _target: str) -> PolicyEvaluation:
    action = str(args.get("action", "")).strip().lower()
    title = str(args.get("title_substring", "")).strip() or "window"
    if action in {"focus", "minimize", "maximize", "restore", "list"}:
        return PolicyEvaluation(
            risk=RiskLevel.LOW_RISK,
            scope_key=f"window_control:{action}",
            reason=f"Non-destructive window control ({action}) on '{title}'.",
        )
    if action == "close":
        if bool(args.get("has_unsaved_work", False)):
            return PolicyEvaluation(
                risk=RiskLevel.HIGH_RISK,
                scope_key=f"window_control:close:{title}",
                reason=f"Closing '{title}' may discard unsaved work.",
            )
        return PolicyEvaluation(
            risk=RiskLevel.MEDIUM_RISK,
            scope_key=f"window_control:close:{title.lower()}",
            reason=f"Close window matching '{title}'.",
        )
    return PolicyEvaluation(
        risk=RiskLevel.HIGH_RISK,
        scope_key=f"window_control:{action or 'unknown'}",
        reason="Unknown window action requires confirmation.",
    )


def _evaluate_copy_file(args: dict[str, object], _target: str) -> PolicyEvaluation:
    overwrite = bool(args.get("overwrite", False))
    dst = str(args.get("dst", "")).strip()
    if overwrite:
        return PolicyEvaluation(
            risk=RiskLevel.HIGH_RISK,
            scope_key=f"copy_file:overwrite:{dst}",
            reason="Overwriting an existing file requires explicit confirmation.",
        )
    return PolicyEvaluation(
        risk=RiskLevel.MEDIUM_RISK,
        scope_key="copy_file:non_overwriting",
        reason="Copy file within approved folder without overwriting.",
    )


def _evaluate_browser_fill_form(args: dict[str, object], _target: str) -> PolicyEvaluation:
    if bool(args.get("submit", False)):
        return PolicyEvaluation(
            risk=RiskLevel.HIGH_RISK,
            scope_key="browser_fill_form:submit",
            reason="Submitting a browser form externally requires confirmation.",
        )
    domain = str(args.get("domain", "page")).strip().lower() or "page"
    return PolicyEvaluation(
        risk=RiskLevel.MEDIUM_RISK,
        scope_key=f"browser_fill_form:{domain}",
        reason=f"Fill browser form on '{domain}' without submitting.",
    )


class PermissionPolicyRegistry:
    """Centralized registry mapping tools and capabilities to risk policies."""

    def __init__(self) -> None:
        self._entries: dict[str, ToolPolicyEntry] = {}

    def register(self, entry: ToolPolicyEntry) -> None:
        self._entries[entry.tool_id] = entry

    def get(self, tool_id: str) -> ToolPolicyEntry | None:
        return self._entries.get(tool_id)

    def list_entries(self) -> list[ToolPolicyEntry]:
        return sorted(self._entries.values(), key=lambda e: (e.category.value, e.tool_id))

    def evaluate(
        self,
        tool_id: str,
        arguments: dict[str, object],
        target: str = "local_desktop",
        *,
        fallback_risk: RiskLevel | None = None,
    ) -> PolicyEvaluation:
        """Evaluate risk using actual arguments, target, and side effects."""
        entry = self._entries.get(tool_id)
        if entry is None:
            # Unknown actions ALWAYS require confirmation (never auto-execute).
            effective = (
                RiskLevel.MEDIUM_RISK
                if fallback_risk == RiskLevel.MEDIUM_RISK
                else RiskLevel.HIGH_RISK
            )
            return PolicyEvaluation(
                risk=effective,
                scope_key=f"unknown:{tool_id}",
                reason=f"Unknown or unregistered action '{tool_id}' requires confirmation.",
            )

        if entry.disabled_by_policy or entry.default_risk == RiskLevel.BLOCKED:
            return PolicyEvaluation(
                risk=RiskLevel.BLOCKED,
                scope_key=tool_id,
                reason=f"Capability '{entry.display_name}' is disabled by security policy.",
                disabled=True,
            )

        if entry.evaluator is not None:
            return entry.evaluator(arguments, target)

        return PolicyEvaluation(
            risk=entry.default_risk,
            scope_key=tool_id,
            reason=entry.description,
        )


def create_default_policy_registry(
    trusted_app: Callable[[str], bool] | None = None,
) -> PermissionPolicyRegistry:
    """Build the default centralized SHRI permission policy registry."""
    reg = PermissionPolicyRegistry()

    reg.register(
        ToolPolicyEntry(
            tool_id="desktop_control",
            display_name="Desktop navigation",
            description="Open local folders, show desktop and focus visible controls.",
            category=PermissionCategory.SYSTEM_AND_WINDOWS,
            default_risk=RiskLevel.LOW_RISK,
        )
    )
    reg.register(
        ToolPolicyEntry(
            tool_id="accounting_entry_change",
            display_name="Edit business records",
            description="Business entry changes require one-time approval.",
            category=PermissionCategory.COMMUNICATION_AND_EXTERNAL,
            default_risk=RiskLevel.HIGH_RISK,
        )
    )
    # Level 1 — Low Risk (Auto-execute on explicit user request)
    reg.register(
        ToolPolicyEntry(
            tool_id="launch_app",
            display_name="Open Trusted Applications",
            description="Open installed applications through the local index.",
            category=PermissionCategory.APPS_AND_WEB,
            default_risk=RiskLevel.LOW_RISK,
            evaluator=lambda args, target: (
                PolicyEvaluation(
                    risk=RiskLevel.LOW_RISK,
                    scope_key="launch_app:" + str(args.get("app_id")),
                    reason="Launch trusted installed app without arguments.",
                )
                if trusted_app and trusted_app(str(args.get("app_id")))
                else _evaluate_launch_app(args, target)
            ),
        )
    )
    reg.register(
        ToolPolicyEntry(
            tool_id="open_browser_url",
            display_name="Open Websites & Web Search",
            description="Open known safe websites or search Google and YouTube.",
            category=PermissionCategory.APPS_AND_WEB,
            default_risk=RiskLevel.LOW_RISK,
            evaluator=_evaluate_open_browser_url,
        )
    )
    reg.register(
        ToolPolicyEntry(
            tool_id="youtube_play",
            display_name="Play YouTube video",
            description="Search YouTube and play a matching video.",
            category=PermissionCategory.MEDIA_AND_AUDIO,
            default_risk=RiskLevel.LOW_RISK,
        )
    )
    reg.register(
        ToolPolicyEntry(
            tool_id="media_control",
            display_name="Media Playback Control",
            description="Play, pause, skip, or stop media playback.",
            category=PermissionCategory.MEDIA_AND_AUDIO,
            default_risk=RiskLevel.LOW_RISK,
        )
    )
    reg.register(
        ToolPolicyEntry(
            tool_id="volume_control",
            display_name="System Volume Control",
            description="Adjust, mute, or unmute system audio volume.",
            category=PermissionCategory.MEDIA_AND_AUDIO,
            default_risk=RiskLevel.LOW_RISK,
        )
    )
    reg.register(
        ToolPolicyEntry(
            tool_id="system_status",
            display_name="System Information & Diagnostics",
            description="Read CPU, RAM, and battery status.",
            category=PermissionCategory.SYSTEM_AND_WINDOWS,
            default_risk=RiskLevel.LOW_RISK,
        )
    )
    reg.register(
        ToolPolicyEntry(
            tool_id="window_control",
            display_name="Window Management",
            description="Minimize, maximize, focus (Low Risk) or close windows (Medium Risk).",
            category=PermissionCategory.SYSTEM_AND_WINDOWS,
            default_risk=RiskLevel.LOW_RISK,
            evaluator=_evaluate_window_control,
        )
    )
    reg.register(
        ToolPolicyEntry(
            tool_id="search_files",
            display_name="Search Approved Directories",
            description="Search filenames within user-approved folders.",
            category=PermissionCategory.FILES_AND_STORAGE,
            default_risk=RiskLevel.LOW_RISK,
        )
    )
    reg.register(
        ToolPolicyEntry(
            tool_id="create_note",
            display_name="Create Notes",
            description="Create a local note on explicit user request.",
            category=PermissionCategory.MEMORY_AND_NOTES,
            default_risk=RiskLevel.LOW_RISK,
        )
    )
    reg.register(
        ToolPolicyEntry(
            tool_id="create_reminder",
            display_name="Create Reminders",
            description="Create a local reminder on explicit user request.",
            category=PermissionCategory.MEMORY_AND_NOTES,
            default_risk=RiskLevel.LOW_RISK,
        )
    )
    reg.register(
        ToolPolicyEntry(
            tool_id="set_appearance",
            display_name="Themes & Appearance",
            description="Change assistant theme, quality, or visual appearance.",
            category=PermissionCategory.SYSTEM_AND_WINDOWS,
            default_risk=RiskLevel.LOW_RISK,
        )
    )
    reg.register(
        ToolPolicyEntry(
            tool_id="read_time",
            display_name="Read Time & Date",
            description="Read current local time and date.",
            category=PermissionCategory.SYSTEM_AND_WINDOWS,
            default_risk=RiskLevel.LOW_RISK,
        )
    )

    # Level 2 — Medium Risk (Configurable: once / session / always for scope / deny)
    reg.register(
        ToolPolicyEntry(
            tool_id="read_clipboard",
            display_name="Read Clipboard",
            description="Read current clipboard text on explicit request.",
            category=PermissionCategory.CLIPBOARD_AND_SCREEN,
            default_risk=RiskLevel.MEDIUM_RISK,
        )
    )
    reg.register(
        ToolPolicyEntry(
            tool_id="screen_capture",
            display_name="Screen Capture & Monitoring",
            description="Capture or monitor active screen content.",
            category=PermissionCategory.CLIPBOARD_AND_SCREEN,
            default_risk=RiskLevel.MEDIUM_RISK,
        )
    )
    reg.register(
        ToolPolicyEntry(
            tool_id="browser_open_page",
            display_name="Isolated Page Reader",
            description="Open and extract read-only text from a web page in an isolated profile.",
            category=PermissionCategory.APPS_AND_WEB,
            default_risk=RiskLevel.MEDIUM_RISK,
        )
    )
    reg.register(
        ToolPolicyEntry(
            tool_id="approved_folder_access",
            display_name="Approved Folder Access",
            description="Access or organize files within user-approved directories.",
            category=PermissionCategory.FILES_AND_STORAGE,
            default_risk=RiskLevel.MEDIUM_RISK,
        )
    )
    reg.register(
        ToolPolicyEntry(
            tool_id="copy_file",
            display_name="Copy Files (Non-Overwriting)",
            description="Copy files within approved folders without overwriting existing files.",
            category=PermissionCategory.FILES_AND_STORAGE,
            default_risk=RiskLevel.MEDIUM_RISK,
            evaluator=_evaluate_copy_file,
        )
    )
    reg.register(
        ToolPolicyEntry(
            tool_id="save_memory",
            display_name="Save Long-Term Memory",
            description="Persist long-term facts to assistant memory.",
            category=PermissionCategory.MEMORY_AND_NOTES,
            default_risk=RiskLevel.MEDIUM_RISK,
        )
    )
    reg.register(
        ToolPolicyEntry(
            tool_id="browser_fill_form",
            display_name="Fill Browser Forms",
            description="Populate browser form fields without submitting.",
            category=PermissionCategory.APPS_AND_WEB,
            default_risk=RiskLevel.MEDIUM_RISK,
            evaluator=_evaluate_browser_fill_form,
        )
    )

    # Level 3 — High Risk (Always Confirm; never auto-allowed) & Disabled Capabilities
    reg.register(
        ToolPolicyEntry(
            tool_id="delete_file",
            display_name="File Deletion & Overwriting",
            description="Delete or overwrite files (disabled unless explicitly enabled).",
            category=PermissionCategory.FILES_AND_STORAGE,
            default_risk=RiskLevel.HIGH_RISK,
            disabled_by_policy=True,
        )
    )
    reg.register(
        ToolPolicyEntry(
            tool_id="bulk_file_modify",
            display_name="Bulk File Modifications",
            description="Modify multiple files at once.",
            category=PermissionCategory.FILES_AND_STORAGE,
            default_risk=RiskLevel.HIGH_RISK,
        )
    )
    reg.register(
        ToolPolicyEntry(
            tool_id="send_email",
            display_name="Send Emails",
            description="Send an email externally (disabled unless explicitly enabled).",
            category=PermissionCategory.COMMUNICATION_AND_EXTERNAL,
            default_risk=RiskLevel.HIGH_RISK,
            disabled_by_policy=True,
        )
    )
    reg.register(
        ToolPolicyEntry(
            tool_id="send_message",
            display_name="Send Messages",
            description="Send a message externally (disabled unless explicitly enabled).",
            category=PermissionCategory.COMMUNICATION_AND_EXTERNAL,
            default_risk=RiskLevel.HIGH_RISK,
            disabled_by_policy=True,
        )
    )
    reg.register(
        ToolPolicyEntry(
            tool_id="publish_social",
            display_name="Publish Social Media Content",
            description="Publish posts or content to social media platforms.",
            category=PermissionCategory.COMMUNICATION_AND_EXTERNAL,
            default_risk=RiskLevel.HIGH_RISK,
            disabled_by_policy=True,
        )
    )
    reg.register(
        ToolPolicyEntry(
            tool_id="install_software",
            display_name="Install or Uninstall Software",
            description="Install, update, or uninstall system software.",
            category=PermissionCategory.SYSTEM_ADMIN_AND_POWER,
            default_risk=RiskLevel.HIGH_RISK,
            disabled_by_policy=True,
        )
    )
    reg.register(
        ToolPolicyEntry(
            tool_id="system_power",
            display_name="Shutdown & Restart",
            description="Shut down, restart, or log off the computer.",
            category=PermissionCategory.SYSTEM_ADMIN_AND_POWER,
            default_risk=RiskLevel.HIGH_RISK,
        )
    )
    reg.register(
        ToolPolicyEntry(
            tool_id="system_config_change",
            display_name="Sensitive System Configuration",
            description="Modify sensitive OS, network, or security settings.",
            category=PermissionCategory.SYSTEM_ADMIN_AND_POWER,
            default_risk=RiskLevel.HIGH_RISK,
            disabled_by_policy=True,
        )
    )
    reg.register(
        ToolPolicyEntry(
            tool_id="financial_transaction",
            display_name="Financial Transactions",
            description="Payments, purchases, or transfers (permanently disabled).",
            category=PermissionCategory.COMMUNICATION_AND_EXTERNAL,
            default_risk=RiskLevel.BLOCKED,
            disabled_by_policy=True,
        )
    )
    reg.register(
        ToolPolicyEntry(
            tool_id="external_share",
            display_name="External Information Sharing",
            description="Share sensitive local data externally.",
            category=PermissionCategory.COMMUNICATION_AND_EXTERNAL,
            default_risk=RiskLevel.HIGH_RISK,
            disabled_by_policy=True,
        )
    )
    reg.register(
        ToolPolicyEntry(
            tool_id="ui_inspect",
            display_name="Inspect Window Controls",
            description="Inspect UI Automation control names and roles in a selected window.",
            category=PermissionCategory.CLIPBOARD_AND_SCREEN,
            default_risk=RiskLevel.MEDIUM_RISK,
        )
    )
    reg.register(
        ToolPolicyEntry(
            tool_id="ui_invoke",
            display_name="Invoke UI Control",
            description="Invoke a verified semantic UI control inside a selected window.",
            category=PermissionCategory.SYSTEM_AND_WINDOWS,
            default_risk=RiskLevel.MEDIUM_RISK,
        )
    )
    reg.register(
        ToolPolicyEntry(
            tool_id="ui_type",
            display_name="Type Text into Verified Field",
            description="Type literal text into a verified non-terminal, non-credential field.",
            category=PermissionCategory.SYSTEM_AND_WINDOWS,
            default_risk=RiskLevel.MEDIUM_RISK,
        )
    )
    reg.register(
        ToolPolicyEntry(
            tool_id="ui_click",
            display_name="Click Inside Verified Window",
            description="Click a text label or coordinate inside a verified target window.",
            category=PermissionCategory.SYSTEM_AND_WINDOWS,
            default_risk=RiskLevel.MEDIUM_RISK,
        )
    )
    reg.register(
        ToolPolicyEntry(
            tool_id="ui_key",
            display_name="Send Navigation Key / Shortcut",
            description=("Press a "
             "safe key or shortcut (e.g. Enter, Tab, Ctrl+F) in a verified window."),
            category=PermissionCategory.SYSTEM_AND_WINDOWS,
            default_risk=RiskLevel.MEDIUM_RISK,
        )
    )
    reg.register(
        ToolPolicyEntry(
            tool_id="ui_scroll",
            display_name="Scroll Inside Verified Window",
            description="Scroll up or down inside a verified target window.",
            category=PermissionCategory.SYSTEM_AND_WINDOWS,
            default_risk=RiskLevel.MEDIUM_RISK,
        )
    )
    reg.register(
        ToolPolicyEntry(
            tool_id="organize_folder",
            display_name="Organize Approved Folder",
            description="Reversibly organize files in an approved folder with collision checks.",
            category=PermissionCategory.FILES_AND_STORAGE,
            default_risk=RiskLevel.MEDIUM_RISK,
        )
    )
    reg.register(
        ToolPolicyEntry(
            tool_id="undo_file_ops",
            display_name="Undo File Operations",
            description="Revert the last journaled file batch if destinations are unchanged.",
            category=PermissionCategory.FILES_AND_STORAGE,
            default_risk=RiskLevel.MEDIUM_RISK,
        )
    )
    reg.register(
        ToolPolicyEntry(
            tool_id="spreadsheet_analyze",
            display_name="Analyze Local Spreadsheet",
            description="Read and verify totals/formulas in a local spreadsheet copy.",
            category=PermissionCategory.FILES_AND_STORAGE,
            default_risk=RiskLevel.LOW_RISK,
        )
    )
    reg.register(
        ToolPolicyEntry(
            tool_id="tally_status",
            display_name="TallyPrime Health & Active Company",
            description="Check configured local TallyPrime XML endpoint and active company.",
            category=PermissionCategory.APPS_AND_WEB,
            default_risk=RiskLevel.LOW_RISK,
        )
    )
    reg.register(
        ToolPolicyEntry(
            tool_id="tally_lookup",
            display_name="TallyPrime Ledger & Group Lookup",
            description="Query groups, ledgers, and balances from local TallyPrime XML.",
            category=PermissionCategory.APPS_AND_WEB,
            default_risk=RiskLevel.LOW_RISK,
        )
    )
    reg.register(
        ToolPolicyEntry(
            tool_id="tally_create_ledger_draft",
            display_name="TallyPrime Ledger Draft",
            description="Validate and preview a TallyPrime ledger creation draft without posting.",
            category=PermissionCategory.APPS_AND_WEB,
            default_risk=RiskLevel.MEDIUM_RISK,
        )
    )
    reg.register(
        ToolPolicyEntry(
            tool_id="tally_submit_ledger",
            display_name="TallyPrime Submit Ledger",
            description="Post a validated ledger creation to the configured local TallyPrime.",
            category=PermissionCategory.COMMUNICATION_AND_EXTERNAL,
            default_risk=RiskLevel.HIGH_RISK,
        )
    )
    reg.register(
        ToolPolicyEntry(
            tool_id="prepare_draft",
            display_name="Prepare Communication Draft",
            description="Prepare an email or message draft for user review without sending.",
            category=PermissionCategory.COMMUNICATION_AND_EXTERNAL,
            default_risk=RiskLevel.MEDIUM_RISK,
        )
    )

    return reg
