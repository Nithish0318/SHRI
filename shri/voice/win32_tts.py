"""Windows SAPI local speech synthesis adapter (zero remote TTS)."""

from __future__ import annotations

import threading


class WindowsSapiTts:
    """Local Windows SAPI.SpVoice TTS engine implementing LocalTtsEngine."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._voice: object | None = None

    def _get_voice(self) -> object:
        if self._voice is None:
            import win32com.client

            self._voice = win32com.client.Dispatch("SAPI.SpVoice")
        return self._voice

    def list_voices(self) -> list[str]:
        try:
            voice = self._get_voice()
            tokens = voice.GetVoices()  # type: ignore[attr-defined]
            return [str(tokens.Item(i).GetDescription()) for i in range(int(tokens.Count))]
        except Exception:
            return []

    def speak(self, text: str, *, language: str = "English") -> bool:
        if not text.strip():
            return False
        try:
            with self._lock:
                voice = self._get_voice()
                # SVSFlagsAsync = 1 so stop() can purge immediately
                voice.Speak(text, 1)  # type: ignore[attr-defined]
            return True
        except Exception:
            return False

    def stop(self) -> None:
        try:
            with self._lock:
                if self._voice is not None:
                    # SVSFPurgeBeforeSpeak = 2
                    self._voice.Speak("", 2)  # type: ignore[attr-defined]
        except Exception:
            return
