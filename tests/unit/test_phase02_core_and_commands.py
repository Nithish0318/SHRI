"""Phase 02 tests: states, Stop all, local commands, notes, reminders, and Qt smoke."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from shri.bootstrap import create_app_context
from shri.core.models import RequestOrigin, UserRequest
from shri.core.state import AssistantState


class FakeClock:
    def __init__(self, initial: datetime) -> None:
        self._now = initial

    def now(self) -> datetime:
        return self._now

    def advance(self, seconds: int) -> None:
        self._now = self._now + timedelta(seconds=seconds)


def test_stop_all_cancels_tokens_clears_approvals_and_mutes(tmp_runtime_dir: Path) -> None:
    ctx = create_app_context(tmp_runtime_dir)
    try:
        ctx.controller.set_state(AssistantState.PROCESSING)
        ctx.controller.update_permissions(
            microphone_muted=False,
            monitoring_mode="smart",
            cloud_enabled=True,
        )
        token = ctx.controller.new_request_token()
        ctx.broker.create_ticket(
            request_id="r1",
            tool_id="launch_app",
            source="typed",
            target="local_desktop",
            arguments={"app_id": "calculator"},
            preview_text="Open Calculator",
        )

        invalidated = ctx.controller.stop_all()
        assert invalidated == 1
        assert token.is_cancelled is True
        assert ctx.controller.state == AssistantState.IDLE
        assert ctx.controller.permissions.microphone_muted is True
        assert ctx.controller.permissions.monitoring_mode == "off"
        assert ctx.controller.permissions.cloud_enabled is False
    finally:
        ctx.shutdown()


def test_local_commands_time_notes_reminders_and_clarification(tmp_runtime_dir: Path) -> None:
    clock = FakeClock(datetime(2026, 12, 30, 6, 30, 0, tzinfo=UTC))  # 12:00 PM IST
    ctx = create_app_context(tmp_runtime_dir, clock=clock)
    try:
        # Time
        r_time = ctx.request_handler.handle(
            UserRequest(request_id="t1", origin=RequestOrigin.TYPED, text="time")
        )
        assert "12:00 PM" in r_time.reply_text
        assert "Asia/Kolkata" in r_time.reply_text

        # Note create + list
        r_note = ctx.request_handler.handle(
            UserRequest(request_id="n1", origin=RequestOrigin.TYPED, text="note test offline")
        )
        assert "Note save pannitten" in r_note.reply_text
        r_notes = ctx.request_handler.handle(
            UserRequest(request_id="n2", origin=RequestOrigin.TYPED, text="notes")
        )
        assert "test offline" in r_notes.reply_text

        # Ambiguous reminder time asks for AM/PM clarification
        r_ambig = ctx.request_handler.handle(
            UserRequest(request_id="rem1", origin=RequestOrigin.TYPED, text="remind call at 7:00")
        )
        assert r_ambig.needs_clarification is True
        assert "AM-aa illa PM-aa" in r_ambig.reply_text

        # Explicit relative reminder
        r_rem = ctx.request_handler.handle(
            UserRequest(
                request_id="rem2",
                origin=RequestOrigin.TYPED,
                text="remind standup in 15 minutes",
            )
        )
        assert "Reminder set" in r_rem.reply_text
        assert len(ctx.reminders.list_pending()) == 1

        # Chrome + YouTube URL commands route to open_browser_url and auto-execute (Level 1)
        r_yt = ctx.request_handler.handle(
            UserRequest(
                request_id="yt1",
                origin=RequestOrigin.TYPED,
                text="open youtube in chrome",
            ),
            approval_callback=lambda _t: False,
        )
        assert r_yt.handled_locally is True
        assert r_yt.kind.value=="action_pending"
        assert "Requested https://www.youtube.com in chrome" in r_yt.reply_text

        r_yt_ta = ctx.request_handler.handle(
            UserRequest(
                request_id="yt2",
                origin=RequestOrigin.TYPED,
                text="chrome la youtube open pannu",
            ),
            approval_callback=lambda _t: False,
        )
        assert r_yt_ta.handled_locally is True
        assert "Requested https://www.youtube.com in chrome" in r_yt_ta.reply_text
    finally:
        ctx.shutdown()
