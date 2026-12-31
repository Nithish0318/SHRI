"""Tests for centralized 3-tier risk-based PermissionManager and policy registry."""

from __future__ import annotations

from pathlib import Path

from shri.application.execute_tool import ToolExecutor
from shri.bootstrap import create_app_context
from shri.core.cancellation import CancellationToken
from shri.core.models import ActionStatus, ProviderCapability, RequestOrigin
from shri.security.approvals import ApprovalBroker, ApprovalTicket
from shri.security.permission_manager import PermissionManager, PermissionStore
from shri.security.policy import (
    PermissionCategory,
    PermissionDecision,
    RiskLevel,
    ToolPolicyEntry,
    create_default_policy_registry,
)
from shri.tools.clipboard import build_read_clipboard_tool
from shri.tools.registry import StrictToolArgs, ToolRegistry, ToolSpec
from shri.tools.windows import (
    WINDOW_CONTROL_TOOL,
    build_launch_app_tool,
    build_media_control_tool,
    build_open_browser_url_tool,
    build_volume_control_tool,
)
from shri.ui.studio.presenter import StudioPresenter


def test_level1_low_risk_auto_executes_without_confirmation(tmp_runtime_dir: Path) -> None:
    launched_apps: list[str] = []
    launched_urls: list[tuple[str, str]] = []
    volume_calls: list[tuple[str, int | None]] = []
    media_calls: list[str] = []
    prompts: list[str] = []

    registry = ToolRegistry()
    registry.register(
        build_launch_app_tool(launcher=lambda exe: (launched_apps.append(exe) or True, "pid=1"))
    )
    registry.register(
        build_open_browser_url_tool(
            launcher=lambda b, u: (launched_urls.append((b, u)) or True, "pid=2")
        )
    )
    registry.register(
        build_volume_control_tool(
            controller=lambda a, level: (volume_calls.append((a, level)) or True, f"ok:{a}")
        )
    )
    registry.register(
        build_media_control_tool(controller=lambda a: (media_calls.append(a) or True, f"ok:{a}"))
    )

    broker = ApprovalBroker()
    pm = PermissionManager(broker=broker)
    executor = ToolExecutor(registry=registry, broker=broker, permission_manager=pm)

    def fail_if_prompted(ticket: ApprovalTicket) -> PermissionDecision:
        prompts.append(ticket.tool_id)
        return PermissionDecision.DENY

    try:
        # Typed, spoken, and explicit AI tool call all auto-execute Level 1 actions
        r1 = executor.execute_request(
            request_id="l1-chrome",
            source=RequestOrigin.TYPED.value,
            tool_name="launch_app",
            raw_args={"app_id": "chrome"},
            cancellation=CancellationToken(),
            approval_callback=fail_if_prompted,
        )
        r2 = executor.execute_request(
            request_id="l1-yt",
            source=RequestOrigin.SPOKEN.value,
            tool_name="open_browser_url",
            raw_args={"url": "https://www.youtube.com", "browser": "default"},
            cancellation=CancellationToken(),
            approval_callback=fail_if_prompted,
        )
        r3 = executor.execute_request(
            request_id="l1-vol",
            source=RequestOrigin.AI_TOOL.value,
            tool_name="volume_control",
            raw_args={"action": "up"},
            cancellation=CancellationToken(),
            approval_callback=fail_if_prompted,
            explicit_user_request=True,
        )
        r4 = executor.execute_request(
            request_id="l1-media",
            source=RequestOrigin.SPOKEN.value,
            tool_name="media_control",
            raw_args={"action": "pause"},
            cancellation=CancellationToken(),
            approval_callback=fail_if_prompted,
        )
        assert r1.status == ActionStatus.VERIFIED
        assert r2.status == ActionStatus.VERIFIED
        assert r3.status == ActionStatus.VERIFIED
        assert r4.status == ActionStatus.VERIFIED
        assert launched_apps == ["chrome.exe"]
        assert launched_urls == [("default", "https://www.youtube.com")]
        assert volume_calls == [("up", None)]
        assert media_calls == ["pause"]
        assert prompts == []
    finally:
        executor.shutdown()


def test_untrusted_content_and_non_explicit_never_auto_execute() -> None:
    registry = ToolRegistry()
    launched: list[str] = []
    registry.register(
        build_launch_app_tool(launcher=lambda exe: (launched.append(exe) or True, "pid=1"))
    )
    broker = ApprovalBroker()
    pm = PermissionManager(broker=broker)
    executor = ToolExecutor(registry=registry, broker=broker, permission_manager=pm)
    try:
        # OCR / Web / Screen content must NEVER be treated as user authorization
        for bad_origin in (
            RequestOrigin.WEB_CONTENT,
            RequestOrigin.OCR_TEXT,
            RequestOrigin.SCREEN_CONTENT,
        ):
            res = executor.execute_request(
                request_id=f"bad-{bad_origin.value}",
                source=bad_origin.value,
                tool_name="launch_app",
                raw_args={"app_id": "chrome"},
                cancellation=CancellationToken(),
                approval_callback=lambda _t: True,
            )
            assert res.status == ActionStatus.DENIED
            assert res.evidence == "untrusted_origin"

        # Non-explicit AI tool call must NOT auto-execute even a Level 1 tool
        prompted: list[str] = []
        res_non_explicit = executor.execute_request(
            request_id="ai-non-explicit",
            source=RequestOrigin.AI_TOOL.value,
            tool_name="launch_app",
            raw_args={"app_id": "chrome"},
            cancellation=CancellationToken(),
            approval_callback=lambda t: prompted.append(t.tool_id) or False,
            explicit_user_request=False,
        )
        assert prompted == ["launch_app"]
        assert res_non_explicit.status == ActionStatus.DENIED
        assert launched == []
    finally:
        executor.shutdown()


def test_level2_medium_risk_options_persistence_and_revocation(tmp_runtime_dir: Path) -> None:
    store_path = tmp_runtime_dir / "permissions.json"
    registry = ToolRegistry()
    registry.register(build_read_clipboard_tool(reader=lambda: "hello clipboard"))

    broker1 = ApprovalBroker()
    pm1 = PermissionManager(broker=broker1, store=PermissionStore(store_path))
    executor1 = ToolExecutor(registry=registry, broker=broker1, permission_manager=pm1)

    prompts: list[ApprovalTicket] = []

    def decide(decision: PermissionDecision):
        def _cb(ticket: ApprovalTicket) -> PermissionDecision:
            prompts.append(ticket)
            return decision

        return _cb

    try:
        # 1. Deny -> denied
        r_deny = executor1.execute_request(
            request_id="clip-deny",
            source=RequestOrigin.TYPED.value,
            tool_name="read_clipboard",
            raw_args={},
            cancellation=CancellationToken(),
            approval_callback=decide(PermissionDecision.DENY),
        )
        assert r_deny.status == ActionStatus.DENIED
        assert len(prompts) == 1
        assert set(prompts[0].allowed_decisions) == {
            "allow_once",
            "allow_session",
            "allow_always_scope",
            "deny",
        }

        # 2. Allow once -> executes, next call prompts again
        r_once = executor1.execute_request(
            request_id="clip-once",
            source=RequestOrigin.TYPED.value,
            tool_name="read_clipboard",
            raw_args={},
            cancellation=CancellationToken(),
            approval_callback=decide(PermissionDecision.ALLOW_ONCE),
        )
        assert r_once.status == ActionStatus.VERIFIED
        assert len(prompts) == 2

        # 3. Allow for this session -> second call does not prompt; clear_session_approvals resets
        r_sess1 = executor1.execute_request(
            request_id="clip-sess-1",
            source=RequestOrigin.TYPED.value,
            tool_name="read_clipboard",
            raw_args={},
            cancellation=CancellationToken(),
            approval_callback=decide(PermissionDecision.ALLOW_SESSION),
        )
        assert r_sess1.status == ActionStatus.VERIFIED
        assert len(prompts) == 3

        r_sess2 = executor1.execute_request(
            request_id="clip-sess-2",
            source=RequestOrigin.SPOKEN.value,
            tool_name="read_clipboard",
            raw_args={},
            cancellation=CancellationToken(),
            approval_callback=decide(PermissionDecision.DENY),
        )
        assert r_sess2.status == ActionStatus.VERIFIED
        assert len(prompts) == 3  # no prompt

        pm1.clear_session_approvals()

        # 4. Always allow for this specific scope -> persists across PermissionManager instances
        r_always = executor1.execute_request(
            request_id="clip-always-1",
            source=RequestOrigin.TYPED.value,
            tool_name="read_clipboard",
            raw_args={},
            cancellation=CancellationToken(),
            approval_callback=decide(PermissionDecision.ALLOW_ALWAYS_SCOPE),
        )
        assert r_always.status == ActionStatus.VERIFIED
        assert len(prompts) == 4
    finally:
        executor1.shutdown()

    # Reload from disk in a fresh PermissionManager
    broker2 = ApprovalBroker()
    pm2 = PermissionManager(broker=broker2, store=PermissionStore(store_path))
    executor2 = ToolExecutor(registry=registry, broker=broker2, permission_manager=pm2)
    try:
        r_reloaded = executor2.execute_request(
            request_id="clip-always-2",
            source=RequestOrigin.TYPED.value,
            tool_name="read_clipboard",
            raw_args={},
            cancellation=CancellationToken(),
            approval_callback=lambda _t: PermissionDecision.DENY,
        )
        assert r_reloaded.status == ActionStatus.VERIFIED

        # Revoke stored permission -> prompts again
        assert pm2.revoke_approval("read_clipboard", "read_clipboard") is True
        r_after_revoke = executor2.execute_request(
            request_id="clip-after-revoke",
            source=RequestOrigin.TYPED.value,
            tool_name="read_clipboard",
            raw_args={},
            cancellation=CancellationToken(),
            approval_callback=lambda _t: PermissionDecision.DENY,
        )
        assert r_after_revoke.status == ActionStatus.DENIED
    finally:
        executor2.shutdown()


def test_argument_aware_risk_evaluation() -> None:
    policies = create_default_policy_registry()

    # Window control: focus/minimize/maximize -> LOW_RISK; close -> MEDIUM_RISK; unsaved ->
    # HIGH_RISK
    assert (
        policies.evaluate(
            "window_control", {"title_substring": "Chrome", "action": "minimize"}
        ).risk
        == RiskLevel.LOW_RISK
    )
    assert (
        policies.evaluate("window_control", {"title_substring": "Chrome", "action": "close"}).risk
        == RiskLevel.MEDIUM_RISK
    )
    assert (
        policies.evaluate(
            "window_control",
            {"title_substring": "Notepad", "action": "close", "has_unsaved_work": True},
        ).risk
        == RiskLevel.HIGH_RISK
    )

    # Copy file: non-overwriting -> MEDIUM_RISK; overwrite=True -> HIGH_RISK
    assert (
        policies.evaluate("copy_file", {"src": "a.txt", "dst": "b.txt", "overwrite": False}).risk
        == RiskLevel.MEDIUM_RISK
    )
    assert (
        policies.evaluate("copy_file", {"src": "a.txt", "dst": "b.txt", "overwrite": True}).risk
        == RiskLevel.HIGH_RISK
    )

    # Unknown tool -> HIGH_RISK (always requires confirmation)
    assert policies.evaluate("mystery_tool", {}).risk == RiskLevel.HIGH_RISK


def test_level3_high_risk_always_confirms_and_cannot_be_persisted(tmp_runtime_dir: Path) -> None:
    store_path = tmp_runtime_dir / "permissions.json"
    policies = create_default_policy_registry()

    # Enable a Level 3 capability (e.g., send_email) for this test
    policies.register(
        ToolPolicyEntry(
            tool_id="send_email",
            display_name="Send Emails",
            description="Send an email externally.",
            category=PermissionCategory.COMMUNICATION_AND_EXTERNAL,
            default_risk=RiskLevel.HIGH_RISK,
            disabled_by_policy=False,
        )
    )

    class SendEmailArgs(StrictToolArgs):
        recipient: str
        message: str

    sent: list[tuple[str, str]] = []
    registry = ToolRegistry()
    registry.register(
        ToolSpec(
            name="send_email",
            description="Send email",
            args_model=SendEmailArgs,
            risk=RiskLevel.HIGH_RISK,
            category="email",
            timeout_seconds=5.0,
            preview=lambda a: f"Send email to {a.recipient}: {a.message}",  # type: ignore[attr-defined]
            execute=lambda a: (
                sent.append((a.recipient, a.message)) or ActionStatus.VERIFIED,  # type: ignore[attr-defined]
                "sent",
                f"Sent email to {a.recipient}.",  # type: ignore[attr-defined]
            ),
        )
    )
    registry.register(WINDOW_CONTROL_TOOL)

    broker = ApprovalBroker()
    pm = PermissionManager(
        policy_registry=policies,
        broker=broker,
        store=PermissionStore(store_path),
    )
    executor = ToolExecutor(registry=registry, broker=broker, permission_manager=pm)
    prompts: list[ApprovalTicket] = []

    def try_persist_cb(ticket: ApprovalTicket) -> PermissionDecision:
        prompts.append(ticket)
        return PermissionDecision.ALLOW_ALWAYS_SCOPE

    try:
        r1 = executor.execute_request(
            request_id="email-1",
            source=RequestOrigin.TYPED.value,
            tool_name="send_email",
            raw_args={"recipient": "alice@example.com", "message": "Hello"},
            cancellation=CancellationToken(),
            approval_callback=try_persist_cb,
        )
        assert r1.status == ActionStatus.VERIFIED
        assert prompts[0].allowed_decisions == ("allow_once", "deny")

        # Second call MUST STILL prompt (never persisted or session-cached)
        r2 = executor.execute_request(
            request_id="email-2",
            source=RequestOrigin.TYPED.value,
            tool_name="send_email",
            raw_args={"recipient": "alice@example.com", "message": "Hello again"},
            cancellation=CancellationToken(),
            approval_callback=lambda t: prompts.append(t) or PermissionDecision.DENY,
        )
        assert r2.status == ActionStatus.DENIED
        assert len(prompts) == 2
        assert len(sent) == 1
    finally:
        executor.shutdown()


def test_studio_presenter_exposes_and_revokes_permissions(tmp_runtime_dir: Path) -> None:
    ctx = create_app_context(tmp_runtime_dir)
    try:
        # Grant a session permission
        ctx.permission_manager.authorize(
            request_id="grant-1",
            source=RequestOrigin.TYPED.value,
            tool_id="read_clipboard",
            arguments={},
            target="local_desktop",
            cancellation=CancellationToken(),
            preview_text="Read clipboard",
            approval_callback=lambda _t: PermissionDecision.ALLOW_SESSION,
        )

        settings_box = [ctx.settings]
        presenter = StudioPresenter(
            controller=ctx.controller,
            request_handler=ctx.request_handler,
            settings_store=ctx.settings_store,
            get_settings=lambda: settings_box[0],
            update_settings=lambda s: settings_box.__setitem__(0, s),
            notes=ctx.notes,
            reminders=ctx.reminders,
            usage_tracker=ctx.usage_tracker,
            provider_capabilities=[
                ProviderCapability(
                    provider_id="local_commands",
                    text=True,
                    offline=True,
                    billing_type="free_local",
                )
            ],
            provider_models={},
            selected_models={},
            permission_manager=ctx.permission_manager,
        )
        snap = presenter.snapshot()
        assert "toolPermissions" in snap
        assert len(snap["toolPermissions"]["storedApprovals"]) == 1
        assert len(snap["toolPermissions"]["policies"]) >= 15

        res = presenter.revoke_permission("read_clipboard", "read_clipboard")
        assert res["revoked"] is True
        assert res["toolPermissions"]["storedApprovals"] == []
    finally:
        ctx.shutdown()
