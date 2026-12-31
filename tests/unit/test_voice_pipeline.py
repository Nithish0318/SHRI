"""Unit and integration tests for SHRI voice pipeline, TinyASR, openWakeWord, VAD, and TTS."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from shri.application.execute_tool import ToolExecutor
from shri.application.handle_request import CommandResponse, RequestHandler
from shri.config.settings import Settings, SettingsStore
from shri.core.events import EventBus
from shri.core.models import UserRequest
from shri.core.state import AssistantState
from shri.memory.database import Database
from shri.memory.repositories.local_store import SqliteNoteRepository, SqliteReminderRepository
from shri.security.approvals import ApprovalBroker
from shri.services.lifecycle import AssistantController
from shri.tools.registry import ToolRegistry
from shri.voice.audio import BoundedAudioQueue
from shri.voice.interruption import VoicePipeline
from shri.voice.speech_output import SpeechOutputQueue
from shri.voice.tinyasr import TinyAsrRecognizer, TranscriptEvent, TranscriptKind
from shri.voice.vad import SilenceEndpointDetector, compute_rms
from shri.voice.wake import OpenWakeWordDetector, WakeGate
from shri.voice.worker import VoiceService


@dataclass
class FakeTts:
    spoken: list[tuple[str, str]] = field(default_factory=list)
    stopped: int = 0

    def list_voices(self) -> list[str]:
        return ["FakeVoice-EN"]

    def speak(self, text: str, *, language: str = "English") -> bool:
        self.spoken.append((text, language))
        return True

    def stop(self) -> None:
        self.stopped += 1


def _build_core(
    tmp_path: Path,
) -> tuple[AssistantController, RequestHandler, SettingsStore, Settings]:
    db = Database(tmp_path / "shri.db")
    db.migrate()
    bus = EventBus()
    broker = ApprovalBroker()
    ctrl = AssistantController(event_bus=bus, broker=broker)
    notes = SqliteNoteRepository(database=db)
    reminders = SqliteReminderRepository(database=db)
    executor = ToolExecutor(registry=ToolRegistry(), broker=broker)
    handler = RequestHandler(tool_executor=executor, notes=notes, reminders=reminders)
    store = SettingsStore(tmp_path / "settings.json")
    settings = store.load()
    return ctrl, handler, store, settings


def test_vad_detects_speech_and_trailing_silence() -> None:
    vad = SilenceEndpointDetector(sensitivity=0.5, silence_ms=200, min_speech_ms=80)
    # 120 ms of loud 440 Hz tone -> speech onset
    tone = [0.25 * math.sin(2.0 * math.pi * 440.0 * i / 16000.0) for i in range(1920)]
    r1 = vad.process(tone)
    assert r1.is_speech is True
    assert r1.speech_started is True
    assert r1.end_of_turn is False

    # 250 ms of silence -> end of turn
    silence = [0.0] * 4000
    r2 = vad.process(silence)
    assert r2.is_speech is False
    assert r2.end_of_turn is True
    assert compute_rms(tone) > 0.2


def test_openwakeword_hey_shri_reports_limitation() -> None:
    det = OpenWakeWordDetector("hey_shri")
    ok, msg = det.is_available()
    assert ok is False
    assert "Hey Shri" in msg


def test_openwakeword_gate_respects_mute_and_cooldown() -> None:
    class AlwaysWake:
        def detect(self, float_samples_16k: list[float], *, sensitivity: float) -> bool:
            return True

    gate = WakeGate(enabled=True, microphone_muted=True, sensitivity=0.5, cooldown_seconds=3.0)
    assert gate.process_frame(AlwaysWake(), [0.1] * 1280, 1.0) is False
    gate.microphone_muted = False
    assert gate.process_frame(AlwaysWake(), [0.1] * 1280, 1.0) is True
    assert gate.process_frame(AlwaysWake(), [0.1] * 1280, 2.0) is False  # cooldown
    assert gate.process_frame(AlwaysWake(), [0.1] * 1280, 5.0) is True


def test_voice_pipeline_routes_spoken_to_remote_provider_and_interrupts() -> None:
    class FakeHandler:
        def handle(
            self, req: UserRequest, *, approval_callback: object | None = None
        ) -> CommandResponse:
            return CommandResponse(request_id=req.request_id, reply_text="", handled_locally=False)

    bus = EventBus()
    ctrl = AssistantController(event_bus=bus, broker=ApprovalBroker())
    tts = FakeTts()
    out_q = SpeechOutputQueue(tts)
    routed_texts: list[str] = []

    pipeline = VoicePipeline(
        controller=ctrl,
        handler=FakeHandler(),  # type: ignore[arg-type]
        audio_queue=BoundedAudioQueue(),
        speech_output=out_q,
        on_route_spoken=lambda req: (routed_texts.append(req.text), f"ChatGPT: {req.text}")[1],
    )

    # Partial never executes
    assert (
        pipeline.handle_transcript(
            TranscriptEvent(kind=TranscriptKind.PARTIAL, text="open calc", language="English")
        )
        is None
    )

    # Committed executes via on_route_spoken (e.g. chatgpt_plan)
    resp = pipeline.handle_transcript(
        TranscriptEvent(
            kind=TranscriptKind.END_OF_TURN,
            text="explain transformers",
            language="English",
        )
    )
    assert resp is not None
    assert resp.reply_text == "ChatGPT: explain transformers"
    assert routed_texts == ["explain transformers"]

    # Voice stop interrupts
    stop_resp = pipeline.handle_transcript(
        TranscriptEvent(kind=TranscriptKind.END_OF_TURN, text="Shri, stop.", language="English")
    )
    assert stop_resp is not None
    assert stop_resp.reply_text == "Stopped."
    assert tts.stopped >= 1


def test_tinyasr_real_dll_and_models_if_installed() -> None:
    asr = TinyAsrRecognizer(language="Tanglish")
    ok, detail = asr.is_available()
    assert ok is True, f"Expected TinyASR to be set up: {detail}"
    # Feed 0.7s of silence: should load DLL + en/ta/tinylid cleanly without crashing
    events = asr.accept_audio([0.0] * 11200)
    assert isinstance(events, list)
    events.extend(asr.finish_utterance())
    assert events == []
    asr.close()


def test_voice_service_no_duplicate_streams_and_mute_releases(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctrl, handler, _store, settings = _build_core(tmp_path)
    svc = VoiceService(
        controller=ctrl,
        request_handler=handler,
        get_settings=lambda: settings,
    )

    starts = 0
    stops = 0

    def fake_start() -> bool:
        nonlocal starts
        starts += 1
        svc.capture._running = True
        svc.capture._stream = object()
        return True

    def fake_stop() -> None:
        nonlocal stops
        stops += 1
        svc.capture._running = False
        svc.capture._stream = None

    monkeypatch.setattr(svc.capture, "start", fake_start)
    monkeypatch.setattr(svc.capture, "stop", fake_stop)

    ok1, _ = svc.start_listening()
    ok2, _ = svc.start_listening()
    assert ok1 and ok2
    assert starts == 1  # Never starts duplicate microphone streams
    assert ctrl.state == AssistantState.LISTENING
    assert not ctrl.permissions.microphone_muted

    svc.stop_listening()
    assert stops == 1
    assert ctrl.permissions.microphone_muted
    assert ctrl.state == AssistantState.IDLE
    svc.shutdown()


def test_spoken_open_youtube_variants_trigger_browser_tool(tmp_path: Path) -> None:
    from shri.tools.windows import build_open_browser_url_tool

    db = Database(tmp_path / "shri_yt.db")
    db.migrate()
    bus = EventBus()
    broker = ApprovalBroker()
    ctrl = AssistantController(event_bus=bus, broker=broker)
    registry = ToolRegistry()
    launched: list[tuple[str, str]] = []
    registry.register(
        build_open_browser_url_tool(
            launcher=lambda b, u: (launched.append((b, u)), (True, "ok"))[1]
        )
    )
    executor = ToolExecutor(registry=registry, broker=broker)
    handler = RequestHandler(
        tool_executor=executor,
        notes=SqliteNoteRepository(database=db),
        reminders=SqliteReminderRepository(database=db),
    )
    pipeline = VoicePipeline(
        controller=ctrl,
        handler=handler,
        audio_queue=BoundedAudioQueue(),
        speech_output=SpeechOutputQueue(FakeTts()),
        approval_callback=lambda _ticket: True,
    )
    resp = pipeline.handle_transcript(
        TranscriptEvent(
            kind=TranscriptKind.END_OF_TURN,
            text="Open You Tube in Chrome.",
            language="English",
        )
    )
    assert resp is not None
    assert resp.handled_locally is True
    assert launched == [("chrome", "https://www.youtube.com")]
