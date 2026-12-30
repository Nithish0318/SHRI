"""Phase 03 tests: ToolSpec validation, approval broker, deduplication, and timeouts."""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from shri.application.execute_tool import ToolExecutor
from shri.bootstrap import create_app_context
from shri.core.cancellation import CancellationToken
from shri.core.errors import ShriError
from shri.core.models import ActionStatus, RequestOrigin, UserRequest
from shri.security.approvals import ApprovalBroker
from shri.security.policy import RiskLevel
from shri.tools.registry import StrictToolArgs, ToolRegistry, ToolSpec


class FakeClock:
    def __init__(self, initial: datetime) -> None:
        self._now = initial

    def now(self) -> datetime:
        return self._now

    def advance(self, seconds: int) -> None:
        self._now = self._now + timedelta(seconds=seconds)


def test_calculator_approval_denial_and_dedup(tmp_runtime_dir: Path) -> None:
    launched: list[str] = []

    def fake_launcher(exe: str) -> tuple[bool, str]:
        launched.append(exe)
        return True, "pid=4242"

    ctx = create_app_context(tmp_runtime_dir, app_launcher=fake_launcher)
    try:
        # 1. Denial opens nothing
        deny_resp = ctx.request_handler.handle(
            UserRequest(
                request_id="req-deny", origin=RequestOrigin.TYPED, text="Calculator open pannu"
            ),
            approval_callback=lambda _ticket: False,
        )
        assert "Denied" in deny_resp.reply_text
        assert launched == []

        # 2. Approval launches once
        ok_resp = ctx.request_handler.handle(
            UserRequest(request_id="req-ok", origin=RequestOrigin.TYPED, text="open calculator"),
            approval_callback=lambda _ticket: True,
        )
        assert "Opened Calculator" in ok_resp.reply_text
        assert launched == ["calc.exe"]

        # 3. Duplicate request_id launches at most once
        dup_resp = ctx.request_handler.handle(
            UserRequest(request_id="req-ok", origin=RequestOrigin.TYPED, text="open calculator"),
            approval_callback=lambda _ticket: True,
        )
        assert "Opened Calculator" in dup_resp.reply_text
        assert launched == ["calc.exe"]
    finally:
        ctx.shutdown()


def test_approval_expires_and_rejects_target_change() -> None:
    clock = FakeClock(datetime(2026, 12, 30, 12, 0, 0, tzinfo=UTC))
    broker = ApprovalBroker(clock=clock, ttl_seconds=30)
    registry = ToolRegistry()
    launched: list[str] = []

    class DummyArgs(StrictToolArgs):
        item: str

    registry.register(
        ToolSpec(
            name="dummy_write",
            description="Dummy write",
            args_model=DummyArgs,
            risk=RiskLevel.APPROVAL_REQUIRED,
            category="test_write",
            timeout_seconds=2.0,
            preview=lambda a: f"Write {a}",
            execute=lambda a: (launched.append("x") or ActionStatus.VERIFIED, "ok", "done"),
        )
    )

    # Target changes between ticket creation and consumption
    current_target = "window_A"
    executor = ToolExecutor(
        registry=registry, broker=broker, target_resolver=lambda: current_target
    )

    def change_target_on_prompt(_ticket: object) -> bool:
        nonlocal current_target
        current_target = "window_B"
        return True

    res = executor.execute_request(
        request_id="t-change",
        source="typed",
        tool_name="dummy_write",
        raw_args={"item": "abc"},
        cancellation=CancellationToken(),
        approval_callback=change_target_on_prompt,
    )
    assert res.status == ActionStatus.DENIED
    assert "Target changed" in res.evidence
    assert launched == []

    # Expired approval
    def expire_on_prompt(_ticket: object) -> bool:
        clock.advance(31)
        return True

    res_exp = executor.execute_request(
        request_id="t-exp",
        source="typed",
        tool_name="dummy_write",
        raw_args={"item": "abc"},
        cancellation=CancellationToken(),
        approval_callback=expire_on_prompt,
    )
    assert res_exp.status == ActionStatus.DENIED
    assert "expired" in res_exp.evidence.lower()
    assert launched == []
    executor.shutdown()


def test_tool_rejects_unknown_fields_and_records_timeout_unknown() -> None:
    registry = ToolRegistry()
    broker = ApprovalBroker()

    class SlowArgs(StrictToolArgs):
        val: str

    def slow_exec(_args: StrictToolArgs) -> tuple[ActionStatus, str, str]:
        time.sleep(0.2)
        return ActionStatus.VERIFIED, "late", "late"

    registry.register(
        ToolSpec(
            name="slow_write",
            description="Slow write",
            args_model=SlowArgs,
            risk=RiskLevel.APPROVAL_REQUIRED,
            category="test_write",
            timeout_seconds=0.05,
            preview=lambda _a: "Slow write",
            execute=slow_exec,
        )
    )

    executor = ToolExecutor(registry=registry, broker=broker)
    with pytest.raises(ShriError):
        registry.validate_args("slow_write", {"val": "ok", "extra_shell": "rm -rf /"})

    res = executor.execute_request(
        request_id="slow-1",
        source="typed",
        tool_name="slow_write",
        raw_args={"val": "ok"},
        cancellation=CancellationToken(),
        approval_callback=lambda _t: True,
    )
    assert res.status == ActionStatus.UNKNOWN
    # Replaying the same request_id returns UNKNOWN without re-executing
    res2 = executor.execute_request(
        request_id="slow-1",
        source="typed",
        tool_name="slow_write",
        raw_args={"val": "ok"},
        cancellation=CancellationToken(),
        approval_callback=lambda _t: True,
    )
    assert res2.status == ActionStatus.UNKNOWN
    executor.shutdown()
