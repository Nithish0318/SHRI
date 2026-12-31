"""Opt-in Gemini Live native audio adapter (disabled unless explicitly enabled)."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import ClassVar

from shri.core.models import ProviderCapability


@dataclass(slots=True)
class GeminiLiveSession:
    """Manages opt-in Gemini Live streaming with inactivity timeout & feminine voice."""

    SUPPORTED_FEMININE_VOICES: ClassVar[tuple[str, ...]] = ("Aoede", "Kore", "Leda", "Zephyr")

    enabled: bool = False
    inactivity_timeout_seconds: float = 120.0
    voice_name: str = "Aoede"
    connected: bool = False
    _last_activity_monotonic: float = 0.0

    def set_voice(self, voice_name: str) -> str:
        """Select a supported Gemini Live feminine voice (defaults to Aoede)."""
        clean = voice_name.strip()
        if clean in self.SUPPORTED_FEMININE_VOICES:
            self.voice_name = clean
        else:
            self.voice_name = "Aoede"
        return self.voice_name

    @property
    def capabilities(self) -> ProviderCapability:
        return ProviderCapability(
            provider_id="gemini_live",
            text=True,
            image=False,
            tools=False,
            native_audio=True,
            offline=False,
            billing_type="paid_api",
        )

    def connect(self, monotonic_time: float, *, disclosed_to_user: bool) -> tuple[bool, str]:
        if not self.enabled:
            return False, "gemini_live_disabled"
        if not disclosed_to_user:
            return False, "live_streaming_disclosure_required"
        self.connected = True
        self._last_activity_monotonic = monotonic_time
        return True, "connected"

    def check_inactivity(self, monotonic_time: float) -> bool:
        """Disconnect automatically after configurable inactivity."""
        if (
            self.connected
            and self.inactivity_timeout_seconds > 0
            and (monotonic_time - self._last_activity_monotonic) >= self.inactivity_timeout_seconds
        ):
            self.disconnect()
            return True
        return False

    def disconnect(self) -> None:
        self.connected = False

    async def stream_audio_turn(
        self,
        pcm16_bytes: bytes,
        *,
        api_key: str,
        model: str = "gemini-2.5-flash",
        monotonic_time: float = 0.0,
    ) -> tuple[str, bytes]:
        """Send one 16 kHz PCM16 utterance to Gemini Live and collect text/audio reply."""
        if not self.enabled or not self.connected:
            raise RuntimeError("Gemini Live session is not connected.")
        if not api_key.strip():
            raise RuntimeError("Gemini API key is required for Gemini Live.")

        from google import genai
        from google.genai import types

        self._last_activity_monotonic = monotonic_time
        client = genai.Client(api_key=api_key)
        text_parts: list[str] = []
        audio_parts: list[bytes] = []

        active_voice = (
            self.voice_name if self.voice_name in self.SUPPORTED_FEMININE_VOICES else "Aoede"
        )
        config = types.LiveConnectConfig(
            response_modalities=[types.Modality.TEXT],
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=active_voice)
                )
            ),
        )
        async with client.aio.live.connect(model=model, config=config) as session:
            await session.send_realtime_input(
                audio=types.Blob(data=pcm16_bytes, mime_type="audio/pcm;rate=16000")
            )
            await session.send_realtime_input(audio_stream_end=True)
            async for response in session.receive():
                sc = getattr(response, "server_content", None)
                if sc is None:
                    continue
                mt = getattr(sc, "model_turn", None)
                if mt and getattr(mt, "parts", None):
                    for part in mt.parts:
                        if getattr(part, "text", None):
                            text_parts.append(str(part.text))
                        inline = getattr(part, "inline_data", None)
                        if inline and getattr(inline, "data", None):
                            audio_parts.append(bytes(inline.data))
                if getattr(sc, "turn_complete", False):
                    break

        return "".join(text_parts).strip(), b"".join(audio_parts)

    def stream_audio_turn_sync(
        self,
        pcm16_bytes: bytes,
        *,
        api_key: str,
        model: str = "gemini-2.5-flash",
        monotonic_time: float = 0.0,
    ) -> tuple[str, bytes]:
        return asyncio.run(
            self.stream_audio_turn(
                pcm16_bytes,
                api_key=api_key,
                model=model,
                monotonic_time=monotonic_time,
            )
        )
