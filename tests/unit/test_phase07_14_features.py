"""Tests for Phases 07-14: voice, wake, memory, browser, files, reminders, and plans."""

from __future__ import annotations

import array
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from shri.application.execute_tool import ToolExecutor
from shri.application.task_plan import PlanExecutor, StepStatus, TaskPlan, TaskStep
from shri.bootstrap import create_app_context
from shri.config.personality import load_personality
from shri.core.cancellation import CancellationToken
from shri.core.errors import ShriError
from shri.core.models import ActionStatus
from shri.memory.database import Database
from shri.memory.repositories.local_store import SqliteReminderRepository
from shri.memory.repositories.memory_store import SqliteMemoryRepository
from shri.providers.gemini_live import GeminiLiveSession
from shri.security.approvals import ApprovalBroker
from shri.security.policy import RiskLevel
from shri.services.reminders import ReminderService
from shri.tools.browser import is_unexpected_redirect, validate_destination_url
from shri.tools.files import SafeFileManager, file_sha256
from shri.tools.registry import StrictToolArgs, ToolRegistry, ToolSpec
from shri.tools.system_status import SYSTEM_STATUS_TOOL
from shri.voice.audio import BoundedAudioQueue, pcm16_to_float32_mono
from shri.voice.interruption import VoicePipeline
from shri.voice.speech_output import SpeechOutputQueue
from shri.voice.tinyasr import TranscriptEvent, TranscriptKind
from shri.voice.wake import WakeGate


class FakeClock:
    def __init__(self, initial: datetime) -> None:
        self._now = initial

    def now(self) -> datetime:
        return self._now

    def advance(self, seconds: int) -> None:
        self._now = self._now + timedelta(seconds=seconds)


def test_voice_partial_ignored_wake_muted_and_stop_interrupts(tmp_runtime_dir: Path) -> None:
    samples = array.array("h", [0, 16384, -16384]).tobytes()
    floats = pcm16_to_float32_mono(samples)
    assert len(floats) == 3
    assert floats[1] == pytest.approx(0.5, abs=1e-3)

    class AlwaysWake:
        def detect(self, _samples: list[float], *, sensitivity: float) -> bool:
            return True

    gate = WakeGate(enabled=True, microphone_muted=True, cooldown_seconds=3.0)
    assert gate.process_frame(AlwaysWake(), floats, 1.0) is False
    gate.microphone_muted = False
    assert gate.process_frame(AlwaysWake(), floats, 1.0) is True
    assert gate.process_frame(AlwaysWake(), floats, 2.0) is False  # cooldown

    ctx = create_app_context(tmp_runtime_dir)
    try:
        pipeline = VoicePipeline(
            controller=ctx.controller,
            handler=ctx.request_handler,
            audio_queue=BoundedAudioQueue(),
            speech_output=SpeechOutputQueue(),
        )
        # Partial transcript must never execute
        partial = TranscriptEvent(kind=TranscriptKind.PARTIAL, text="open calc", language="English")
        assert pipeline.handle_transcript(partial) is None

        # 'Shri, stop' interrupts immediately
        stop_ev = TranscriptEvent(
            kind=TranscriptKind.END_OF_TURN, text="Shri, stop", language="English"
        )
        resp = pipeline.handle_transcript(stop_ev)
        assert resp is not None
        assert "Stopped" in resp.reply_text
    finally:
        ctx.shutdown()

    live = GeminiLiveSession(enabled=False, inactivity_timeout_seconds=60.0)
    assert live.connect(1.0, disclosed_to_user=True)[0] is False
    live.enabled = True
    assert live.connect(1.0, disclosed_to_user=False)[0] is False
    assert live.connect(1.0, disclosed_to_user=True)[0] is True
    assert live.check_inactivity(61.0) is True
    assert live.connected is False

    prof = load_personality()
    assert prof.owner_name == "Nithish"
    assert prof.default_language == "Tanglish"


def test_persistent_memory_crud_restart_and_delete(tmp_runtime_dir: Path) -> None:
    db_path = tmp_runtime_dir / "shri.db"
    db1 = Database(db_path)
    assert db1.migrate() >= 2
    repo1 = SqliteMemoryRepository(db1)
    fact = repo1.save_fact(category="preference", fact_key="editor", fact_value="VS Code")
    assert len(repo1.search_facts("VS Code")) == 1

    # Simulated restart: new Database & repository instance
    db2 = Database(db_path)
    db2.migrate()
    repo2 = SqliteMemoryRepository(db2)
    assert repo2.edit_fact(fact.id, "Neovim") is True
    assert repo2.search_facts("Neovim")[0].fact_value == "Neovim"
    assert repo2.delete_fact(fact.id) is True

    # Restart again: deleted fact must not reappear
    db3 = Database(db_path)
    repo3 = SqliteMemoryRepository(db3)
    assert repo3.search_facts("Neovim") == []


def test_browser_url_and_redirect_validation() -> None:
    assert validate_destination_url("https://example.com/docs").startswith("https://")
    with pytest.raises(ShriError):
        validate_destination_url("javascript:alert(1)")
    assert is_unexpected_redirect("https://example.com/a", "https://evil.com/b") is True
    assert is_unexpected_redirect("https://example.com/a", "https://example.com/b") is False


def test_safe_file_manager_organize_and_undo(tmp_path: Path) -> None:
    root = tmp_path / "approved"
    root.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("do not touch", encoding="utf-8")

    mgr = SafeFileManager(approved_roots=[root])
    with pytest.raises(ShriError):
        mgr.move_file(outside, root / "stolen.txt")
    with pytest.raises(ShriError):
        mgr.create_file(root / "CON.txt", "reserved")

    # Create 20 files, organize them, then undo and compare hashes
    initial_hashes: dict[str, str] = {}
    inbox = root / "inbox"
    archive = root / "archive"
    inbox.mkdir()
    for i in range(20):
        f = inbox / f"doc_{i}.txt"
        f.write_text(f"content-{i}", encoding="utf-8")
        initial_hashes[f.name] = file_sha256(f)

    for i in range(20):
        mgr.move_file(inbox / f"doc_{i}.txt", archive / f"doc_{i}.txt")

    undone, skipped = mgr.undo_last_batch()
    assert undone == 20
    assert skipped == []
    for name, expected_hash in initial_hashes.items():
        restored = inbox / name
        assert restored.exists()
        assert file_sha256(restored) == expected_hash


def test_reminders_recurrence_and_missed_summary(tmp_runtime_dir: Path) -> None:
    clock = FakeClock(datetime(2026, 12, 30, 18, 25, 0, tzinfo=UTC))  # 23:55 IST
    db = Database(tmp_runtime_dir / "shri.db")
    db.migrate()
    repo = SqliteReminderRepository(db, clock=clock)
    svc = ReminderService(repo, clock=clock)

    repo.create(
        message="Midnight check",
        due_utc=clock.now() + timedelta(minutes=10),
        timezone="Asia/Kolkata",
        recurrence_rule="daily",
    )

    clock.advance(600)  # 00:05 IST next day
    batch = svc.poll_due(is_resume=False)
    assert len(batch.due_now) == 1
    assert batch.due_now[0].message == "Midnight check"
    # Daily recurrence scheduled next day
    assert len(repo.list_pending()) == 1

    # Simulate laptop asleep past next occurrence -> missed summary once
    clock.advance(86400 + 600)
    resume_batch = svc.poll_due(is_resume=True)
    assert resume_batch.missed_summary is not None
    assert "Midnight check" in resume_batch.missed_summary


def test_task_plan_limits_cancel_and_checkpoint_resume() -> None:
    registry = ToolRegistry()
    registry.register(SYSTEM_STATUS_TOOL)

    class WriteArgs(StrictToolArgs):
        label: str

    executed: list[str] = []

    def do_write(args: StrictToolArgs) -> tuple[ActionStatus, str, str]:
        assert isinstance(args, WriteArgs)
        executed.append(args.label)
        return ActionStatus.VERIFIED, "ok", args.label

    registry.register(
        ToolSpec(
            name="write_step",
            description="Write step",
            args_model=WriteArgs,
            risk=RiskLevel.APPROVAL_REQUIRED,
            category="test_write",
            timeout_seconds=2.0,
            preview=lambda a: str(a),
            execute=do_write,
        )
    )

    # Max 12 steps enforced
    with pytest.raises(ShriError):
        TaskPlan(
            plan_id="too-big",
            steps=[
                TaskStep(step_id=f"s{i}", tool_name="system_status", raw_args={}) for i in range(13)
            ],
        )

    broker = ApprovalBroker()
    executor = ToolExecutor(registry=registry, broker=broker)
    plan_exec = PlanExecutor(executor)
    plan = TaskPlan(
        plan_id="p1",
        steps=[
            TaskStep(step_id="s1", tool_name="write_step", raw_args={"label": "one"}),
            TaskStep(
                step_id="s2",
                tool_name="write_step",
                raw_args={"label": "two"},
                depends_on=("s1",),
            ),
        ],
    )

    token = CancellationToken()

    def approve_then_cancel(_ticket: object) -> bool:
        return len(executed) == 0

    # Run step 1, deny step 2
    plan_exec.run_plan(
        plan,
        source="typed",
        cancellation=token,
        approval_callback=approve_then_cancel,
    )
    assert plan.steps[0].status == StepStatus.COMPLETED
    assert plan.steps[1].status == StepStatus.FAILED
    assert executed == ["one"]

    # Resume from checkpoint with fresh approval -> step 1 is NOT re-executed
    plan.steps[1].status = StepStatus.PENDING
    plan.steps[1].attempt += 1
    plan_exec.run_plan(
        plan,
        source="typed",
        cancellation=CancellationToken(),
        approval_callback=lambda _t: True,
    )
    assert plan.steps[1].status == StepStatus.COMPLETED
    assert executed == ["one", "two"]
    executor.shutdown()
