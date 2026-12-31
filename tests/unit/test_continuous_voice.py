"""Regression checks through a single worker, actual VAD and simulated PCM capture."""

import asyncio
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from shri.application.routing import RoutedReply
from shri.bootstrap import create_app_context
from shri.core.apps import Application
from shri.core.models import ActionResult, ActionStatus
from shri.core.response import ResponseKind
from shri.core.state import AssistantState
from shri.security.policy import PermissionDecision
from shri.voice.audio import AudioChunk
from shri.voice.response_policy import VoiceResponsePolicy
from shri.voice.tinyasr import TranscriptEvent, TranscriptKind


@pytest.mark.parametrize(
    "unsafe",
    [
        "https://www.example.org/login",
        r"C:\tmp\file.txt",
        "/home/test",
        "PID 123",
        '{"id":12}',
        "HTTP 400 Bad Request",
        "Traceback (most recent call last)",
        "tool_id=launch_app",
        "API error 401",
        "process ID 8",
    ],
)
def test_policy(unsafe: str) -> None:
    for kind in ResponseKind:
        assert unsafe not in VoiceResponsePolicy.speech(kind, unsafe)
    assert not VoiceResponsePolicy.speech(ResponseKind.ACTION_SUCCESS, "Opened Chrome")
    assert not VoiceResponsePolicy.speech(ResponseKind.ACTION_ERROR, "failed")
    assert VoiceResponsePolicy.speech(ResponseKind.CONFIRMATION_REQUIRED, unsafe).startswith(
        "Shall"
    )
    assert VoiceResponsePolicy.speech(
        ResponseKind.CLARIFICATION_REQUIRED, "Which app? Example"
    ).endswith("?")
    assert (
        VoiceResponsePolicy.speech(ResponseKind.CONVERSATION, "Python is useful.\n```py\nx=1\n```")
        == "Python is useful."
    )


def test_one_stream_commands_and_recovery(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = create_app_context(runtime_dir=tmp_path)
    # Exercise matching without depending on installed software or a cold OS scan.
    inventory = [
        Application(name, name + ".exe", "fixture", trusted=True)
        for name in ("Chrome", "Calculator", "Notepad")
    ]
    ctx.app_index.apps = {app.id: app for app in inventory}
    ctx.app_index.updated = time.monotonic()
    v = ctx.voice_service
    capture = MagicMock()
    capture.is_running = False

    def start() -> bool:
        capture.is_running = True
        return True

    capture.start.side_effect = start
    monkeypatch.setattr(v, "_capture", capture)
    recognizer = MagicMock()
    monkeypatch.setattr(v, "_recognizer", recognizer)
    tts = MagicMock()
    v.speech_output.set_engine(tts)
    tools = []
    results = []
    errors = []

    original = ctx.tool_executor.execute_request

    def action(**kwargs):
        if kwargs["tool_name"] == "read_clipboard":
            return original(**kwargs)
        name = kwargs["tool_name"]
        tools.append(name)
        return ActionResult(
            request_id=kwargs["request_id"],
            tool_id=name,
            status=ActionStatus.VERIFIED,
            summary="PID 123",
            evidence="test",
        )

    monkeypatch.setattr(ctx.tool_executor, "execute_request", action)

    def route(req):
        if req.text == "fail":
            raise RuntimeError("HTTP 500")
        if req.text == "cancel":
            raise asyncio.CancelledError
        if req.text == "model action":
            return RoutedReply(
                req.request_id,
                "chatgpt_plan",
                "Opened Chrome",
                False,
                kind=ResponseKind.ACTION_SUCCESS,
            )
        return "Python is a language."

    v.bind_callbacks(
        on_route_spoken=route,
        on_transcript_event=lambda u, r, p: results.append(u),
        on_error=lambda e: errors.append(e),
        approval_callback=lambda ticket: PermissionDecision.DENY,
    )
    assert ctx.settings.voice_idle_timeout_seconds == 0

    def frame(loud):
        v._audio_queue.push(
            AudioChunk(
                pcm16_bytes=(b"\x00\x20" if loud else b"\x00\x00") * 1280, sample_rate_hz=16000
            )
        )

    def turn(text: str) -> None:
        ev = TranscriptEvent(TranscriptKind.END_OF_TURN, text, "English")
        recognizer.finish_utterance.return_value = [ev, ev] if text else []
        v._echo_until = 0
        count = recognizer.finish_utterance.call_count
        for i in range(15):
            frame(i < 4)
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            if (
                recognizer.finish_utterance.call_count > count
                and ctx.controller.state == AssistantState.LISTENING
                and not v._utterance
                and not v._playing.is_set()
            ):
                break
            time.sleep(0.01)
        else:
            pytest.fail("did not recover listening after " + text)
        assert not ctx.controller.permissions.microphone_muted
        assert capture.start.call_count == 1

    try:
        assert v.start_listening()[0]
        v._last_activity_mono -= 700
        for _ in range(20):
            frame(False)
        time.sleep(0.1)
        assert not recognizer.finish_utterance.called
        for text in (
            "Open Chrome.",
            "Open YouTube.",
            "Search for Python tutorials.",
            "Play the first video.",
            "Pause the video.",
            "Increase volume.",
            "What is Python?",
            "Open Calculator.",
            "What time is it?",
            "Open Notepad.",
        ):
            turn(text)
        assert len(results) == 10
        assert tools == [
            "launch_app",
            "open_browser_url",
            "open_browser_url",
            "youtube_play",
            "media_control",
            "volume_control",
            "launch_app",
            "launch_app",
        ]
        assert tts.speak.call_count == 2
        assert tts.speak.call_args_list[0].args[0] == "Python is a language."
        turn("fail")
        assert any(errors)
        turn("cancel")
        turn("")
        turn("model action")
        assert tts.speak.call_count == 2
        turn("Read clipboard.")
        assert errors[-1]
        assert "confirm" in tts.speak.call_args.args[0]
        turn("What time is it?")
        assert tts.speak.call_count == 4
        assert v._worker_thread.is_alive()
        assert not ctx.controller._active_tokens
        # Low-level speaker leakage is ignored before VAD. Sustained near-field
        # input interrupts only playback, without disabling microphone permission.
        v._playing.set()
        v._frame([0.04] * 1280, bytes(2560), ctx.settings)
        assert not v._utterance
        v._frame([0.25] * 1280, bytes(2560), ctx.settings)
        v._frame([0.25] * 1280, bytes(2560), ctx.settings)
        assert v._utterance and not v._playing.is_set()
        assert not ctx.controller.permissions.microphone_muted
        assert capture.start.call_count == 1
    finally:
        ctx.shutdown()
