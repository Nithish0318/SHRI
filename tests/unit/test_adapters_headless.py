"""Headless safety tests for concrete Windows, OCR, TTS, audio, and scheduler adapters."""

from __future__ import annotations

from pathlib import Path

from shri.memory.database import Database
from shri.memory.repositories.local_store import SqliteReminderRepository
from shri.monitoring.ocr import LocalOcrReader
from shri.monitoring.scope import ForegroundSnapshot
from shri.monitoring.win32_capture import MssRegionCapturer
from shri.services.notifications import NotificationService
from shri.services.reminders import ReminderService
from shri.services.scheduler import ReminderSchedulerRunner
from shri.voice.audio import BoundedAudioQueue
from shri.voice.sounddevice_capture import SoundDeviceCapture
from shri.voice.win32_tts import WindowsSapiTts


def test_mss_capturer_refuses_missing_region_without_desktop_fallback() -> None:
    capturer = MssRegionCapturer()
    snap = ForegroundSnapshot(
        hwnd=10,
        process_id=100,
        process_name="Code.exe",
        process_start_time=1.0,
        app_alias="VS Code",
    )
    assert capturer.capture_window(snap, generation=1, region=None) is None


async def test_local_ocr_returns_unsupported_when_tesseract_absent(
    monkeypatch: object,
) -> None:
    reader = LocalOcrReader()
    monkeypatch.setattr("shri.monitoring.ocr.shutil.which", lambda _name: None)  # type: ignore[attr-defined]
    res = await reader.read(b"png-bytes")
    assert res.language == "unsupported"
    assert res.text == ""


def test_tts_audio_and_scheduler_lifecycle(tmp_runtime_dir: Path) -> None:
    tts = WindowsSapiTts()
    tts.stop()

    cap = SoundDeviceCapture(BoundedAudioQueue())
    cap.stop()
    assert cap.is_running is False

    db = Database(tmp_runtime_dir / "shri.db")
    db.migrate()
    sched = ReminderSchedulerRunner(
        reminder_service=ReminderService(SqliteReminderRepository(db)),
        notifications=NotificationService(),
    )
    assert sched.start(interval_seconds=60) is True
    sched.stop()
