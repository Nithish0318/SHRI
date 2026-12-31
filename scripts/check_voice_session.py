"""Interactive Windows smoke test. Discard ambient input and inject SAPI PCM into TinyASR."""

import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

import win32com.client as com
from shri.bootstrap import create_app_context
from shri.voice.audio import AudioChunk


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        c = create_app_context(runtime_dir=Path(tmp))
        v = c.voice_service
        c.permission_manager.access.save("Trusted Desktop", {"apps", "mic", "browser"})
        s = c.settings.model_copy(
            update={
                "provider": "custom",
                "language": "English",
                "input_sensitivity": 0.5,
                "tts_enabled": True,
                "voice_idle_timeout_seconds": 0,
            }
        )
        seen = []
        import shri.tools.youtube as yt
        from shri.application.routing import RoutedReply
        from shri.core.response import ResponseKind

        volume = patch.object(yt, "default_win32_volume_control", return_value=(False, "isolated"))
        media = patch.object(yt, "default_win32_media_control", return_value=(False, "isolated"))
        volume.start()
        media.start()
        spoken = []
        send = v._speak

        def speak(*args):
            spoken.append(True)
            send(*args)

        v._speak = speak

        def answer(req):
            return (
                RoutedReply(
                    req.request_id,
                    "custom",
                    "Python is a programming language.",
                    False,
                    kind=ResponseKind.CONVERSATION,
                )
                if "python" in req.text.lower()
                else RoutedReply(req.request_id, "custom", "Unavailable", False)
            )

        def log(t, r, p):
            seen.append((t.casefold().strip(" .!?"), p))

        v.bind_callbacks(
            get_settings=lambda: s,
            on_transcript_event=log,
            on_route_spoken=answer,
            approval_callback=lambda ticket: False,
        )
        push = v._audio_queue.push
        v._audio_queue.push = lambda chunk: None
        try:
            ok, _ = v.start_listening()
            assert ok
            stream = v.capture._stream
            time.sleep(1)
            for phrase in [
                "Open Chrome",
                "Open YouTube",
                "Search for Python tutorials",
                "Play the first video",
                "Pause the video",
                "Increase volume",
                "What is Python",
                "Open Calculator",
                "What time is it",
                "Open Notepad",
            ]:
                speaker = com.Dispatch("SAPI.SpVoice")
                speaker.Rate = -1
                mem = com.Dispatch("SAPI.SpMemoryStream")
                fmt = mem.Format
                fmt.Type = 18
                mem.Format = fmt
                speaker.AudioOutputStream = mem
                speaker.Speak(phrase)
                data = bytes(mem.GetData()) + bytes(40000)
                start = len(seen)
                for j in range(0, len(data), 2560):
                    push(AudioChunk(data[j : j + 2560]))
                    time.sleep(0.02)
                for _ in range(750):
                    if len(seen) > start and c.controller.state.name == "LISTENING":
                        break
                    time.sleep(0.1)
                assert len(seen) == start + 1 and seen[-1][0] == phrase.casefold()
                assert v.capture.is_running and stream is v.capture._stream
                assert c.controller.state.name == "LISTENING"
                print(phrase, "returned to listening", flush=True)
                time.sleep(0.9)
            assert len(spoken) == 2
        finally:
            media.stop()
            volume.stop()
            c.shutdown()


if __name__ == "__main__" and sys.argv[1:] == ["--live"]:
    main()
