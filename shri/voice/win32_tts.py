"""Windows SAPI local speech synthesis adapter with female voice metadata & amplitude."""

from __future__ import annotations

import math
import struct
import threading
from collections.abc import Callable
from contextlib import suppress
from typing import Protocol
from xml.sax.saxutils import escape as xml_escape

from shri.voice.tts_registry import (
    MISSING_FEMALE_VOICE_MESSAGE,
    TtsVoiceInfo,
    decode_windows_lcid,
    select_female_voice,
)


class _SapiVoiceToken(Protocol):
    """Minimal COM interface for a Windows SAPI voice token."""

    @property
    def Id(self) -> str: ...  # noqa: N802
    def GetDescription(self) -> str: ...  # noqa: N802
    def GetAttribute(self, name: str) -> str: ...  # noqa: N802


class WindowsSapiTts:
    """Local Windows SAPI.SpVoice TTS engine implementing LocalTtsEngine."""

    engine_id = "win32_sapi"
    display_name = "Windows SAPI (Local)"
    supports_pitch = True

    def __init__(
        self,
        *,
        voice_name: str | None = None,
        speed: float = 1.0,
        volume: float = 0.9,
        pitch: int = 0,
        female_only: bool = True,
        output_device: int | str | None = None,
        on_output_level: Callable[[float], None] | None = None,
    ) -> None:
        self._lock = threading.Lock()
        self._voice_name = voice_name
        self._speed = max(0.5, min(2.0, float(speed)))
        self._volume = max(0.0, min(1.0, float(volume)))
        self._pitch = max(-10, min(10, pitch))
        self._female_only = female_only
        self._output_device = output_device
        self._on_output_level = on_output_level
        self._stop_event = threading.Event()
        self._active_voice: object | None = None
        self._last_error: str | None = None
        self._last_selected_voice: str | None = None

    @property
    def last_error(self) -> str | None:
        with self._lock:
            return self._last_error

    @property
    def last_selected_voice(self) -> str | None:
        with self._lock:
            return self._last_selected_voice

    def configure(
        self,
        *,
        voice_name: str | None = None,
        speed: float | None = None,
        volume: float | None = None,
        pitch: int | None = None,
        female_only: bool | None = None,
        output_device: int | str | None = None,
        on_output_level: Callable[[float], None] | None = None,
    ) -> None:
        with self._lock:
            if voice_name is not None:
                self._voice_name = voice_name or None
            if speed is not None:
                self._speed = max(0.5, min(2.0, float(speed)))
            if volume is not None:
                self._volume = max(0.0, min(1.0, float(volume)))
            if pitch is not None:
                self._pitch = max(-10, min(10, pitch))
            if female_only is not None:
                self._female_only = female_only
            if output_device is not None:
                self._output_device = output_device or None
            if on_output_level is not None:
                self._on_output_level = on_output_level

    @staticmethod
    def _co_init() -> None:
        try:
            import pythoncom

            pythoncom.CoInitialize()
        except Exception:
            pass

    @staticmethod
    def _sapi_rate(speed: float) -> int:
        # Map 0.5..2.0 -> SAPI Rate -10..10 (1.0 -> 0)
        if speed >= 1.0:
            return min(10, round((speed - 1.0) * 10.0))
        return max(-10, round((speed - 1.0) * 20.0))

    def list_voice_metadata(self) -> list[TtsVoiceInfo]:
        """Enumerate all installed Windows TTS voices with gender and language metadata."""
        voices_by_desc: dict[str, TtsVoiceInfo] = {}

        # 1. Enumerate via Windows Registry (both classic SAPI and OneCore)
        try:
            import winreg

            reg_roots = (
                (r"SOFTWARE\Microsoft\Speech\Voices\Tokens", "sapi"),
                (r"SOFTWARE\Microsoft\Speech_OneCore\Voices\Tokens", "onecore"),
            )
            for key_path, source_kind in reg_roots:
                try:
                    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key_path) as key:
                        idx = 0
                        while True:
                            try:
                                sub_name = winreg.EnumKey(key, idx)
                                idx += 1
                                with winreg.OpenKey(key, sub_name) as sub:
                                    try:
                                        desc, _ = winreg.QueryValueEx(sub, "")
                                        desc_str = str(desc)
                                    except OSError:
                                        desc_str = sub_name

                                    attrs: dict[str, str] = {}
                                    try:
                                        with winreg.OpenKey(sub, "Attributes") as ak:
                                            a_idx = 0
                                            while True:
                                                try:
                                                    vn, vv, _ = winreg.EnumValue(ak, a_idx)
                                                    a_idx += 1
                                                    attrs[vn] = str(vv)
                                                except OSError:
                                                    break
                                    except OSError:
                                        pass

                                    gender = attrs.get("Gender", "Unknown").strip().lower()
                                    if gender not in {"female", "male"}:
                                        gender = "unknown"
                                    lcid = attrs.get("Language", "")
                                    lang_code, lang_name = decode_windows_lcid(lcid)
                                    voice_name = attrs.get("Name", desc_str)
                                    voices_by_desc[desc_str] = TtsVoiceInfo(
                                        id=sub_name,
                                        name=voice_name,
                                        description=desc_str,
                                        gender=gender,
                                        language_code=lang_code,
                                        language_name=lang_name,
                                        engine_id=self.engine_id,
                                        source=source_kind,
                                    )
                            except OSError:
                                break
                except OSError:
                    continue
        except Exception:
            pass

        # 2. Supplement/verify via SAPI COM SpObjectTokenCategory if registry was empty
        if not voices_by_desc:
            self._co_init()
            try:
                import win32com.client

                cat = win32com.client.Dispatch("SAPI.SpObjectTokenCategory")
                cat.SetId(r"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Speech\Voices", False)
                tokens = cat.EnumerateTokens()
                for i in range(int(tokens.Count)):
                    tok = tokens.Item(i)
                    desc_str = str(tok.GetDescription())
                    gender = str(tok.GetAttribute("Gender") or "unknown").strip().lower()
                    lcid = str(tok.GetAttribute("Language") or "")
                    lang_code, lang_name = decode_windows_lcid(lcid)
                    name = str(tok.GetAttribute("Name") or desc_str)
                    voices_by_desc[desc_str] = TtsVoiceInfo(
                        id=str(tok.Id),
                        name=name,
                        description=desc_str,
                        gender=gender if gender in {"female", "male"} else "unknown",
                        language_code=lang_code,
                        language_name=lang_name,
                        engine_id=self.engine_id,
                        source="sapi",
                    )
            except Exception:
                pass

        return list(voices_by_desc.values())

    def list_voices(self) -> list[str]:
        return [v.description for v in self.list_voice_metadata()]

    def resolve_voice(
        self, *, language: str = "Tanglish"
    ) -> tuple[TtsVoiceInfo | None, str | None]:
        """Select the best compatible voice using metadata (never blind index 0/1)."""
        all_voices = self.list_voice_metadata()
        # Filter to SAPI-compatible tokens first if available, else all
        sapi_voices = [v for v in all_voices if v.source == "sapi"]
        pool = sapi_voices if sapi_voices else all_voices
        selected, err = select_female_voice(
            pool,
            preferred_language=language,
            requested_voice=self._voice_name,
            female_only=self._female_only,
        )
        # If female_only and SAPI pool had no female, check OneCore pool too
        if (
            selected is None
            and self._female_only
            and sapi_voices
            and len(all_voices) > len(sapi_voices)
        ):
            selected, err = select_female_voice(
                all_voices,
                preferred_language=language,
                requested_voice=self._voice_name,
                female_only=True,
            )
        return selected, err

    @staticmethod
    def _resolve_output_device(sd: object, device: int | str | None) -> int | str | None:
        if device is None or isinstance(device, int):
            return device
        clean = device.strip()
        if not clean:
            return None
        try:
            devices = sd.query_devices()  # type: ignore[attr-defined]
            for idx, info in enumerate(devices):
                if (
                    int(info.get("max_output_channels", 0)) > 0
                    and str(info.get("name", "")).strip() == clean
                ):
                    return idx
        except Exception:
            pass
        return clean

    def _enumerate_sapi_tokens(self, voice: object) -> list[_SapiVoiceToken]:
        try:
            tokens = voice.GetVoices()  # type: ignore[attr-defined]
            return [tokens.Item(i) for i in range(int(tokens.Count))]
        except Exception:
            try:
                import win32com.client

                cat = win32com.client.Dispatch("SAPI.SpObjectTokenCategory")
                cat.SetId(r"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Speech\Voices", False)
                tokens = cat.EnumerateTokens()
                return [tokens.Item(i) for i in range(int(tokens.Count))]
            except Exception:
                return []

    def _apply_voice_settings(self, voice: object, *, language: str) -> tuple[bool, str | None]:
        voice.Rate = self._sapi_rate(self._speed)  # type: ignore[attr-defined]
        voice.Volume = int(round(self._volume * 100))  # type: ignore[attr-defined]

        selected, err = self.resolve_voice(language=language)
        if selected is None:
            return False, err or MISSING_FEMALE_VOICE_MESSAGE

        tokens = self._enumerate_sapi_tokens(voice)
        for tok in tokens:
            try:
                desc = tok.GetDescription()
                if (
                    desc == selected.description
                    or selected.name.lower() in desc.lower()
                    or selected.id.lower() in tok.Id.lower()
                ):
                    voice.Voice = tok  # type: ignore[attr-defined]
                    self._last_selected_voice = desc
                    self._last_error = None
                    return True, None
            except Exception:
                continue

        # If selected was from OneCore and not in classic SAPI tokens, check female SAPI token
        if self._female_only:
            for tok in tokens:
                try:
                    gender = (tok.GetAttribute("Gender") or "").strip().lower()
                    if gender == "female":
                        desc = tok.GetDescription()
                        voice.Voice = tok  # type: ignore[attr-defined]
                        self._last_selected_voice = desc
                        self._last_error = None
                        return True, None
                except Exception:
                    continue
            return False, MISSING_FEMALE_VOICE_MESSAGE

        return True, None

    def _format_utterance(self, clean_text: str) -> tuple[str, int]:
        """Return (payload, flags) applying SAPI XML pitch when pitch != 0."""
        if self._pitch == 0:
            return clean_text, 0
        # SVSFIsXML = 8
        escaped = xml_escape(clean_text)
        return f'<pitch absmiddle="{self._pitch}">{escaped}</pitch>', 8

    def speak(self, text: str, *, language: str = "English") -> bool:
        clean = text.strip()
        if not clean:
            return False
        self._stop_event.clear()
        self._co_init()
        try:
            import win32com.client

            voice = win32com.client.Dispatch("SAPI.SpVoice")
            with self._lock:
                self._active_voice = voice
                ok, err = self._apply_voice_settings(voice, language=language)
                if not ok:
                    self._last_error = err
                    return False
                output_device = self._output_device
                level_cb = self._on_output_level
                payload, speak_flags = self._format_utterance(clean)

            # Synthesize to memory stream so we can route to the selected speaker & meter amplitude.
            try:
                import sounddevice as sd

                mem_stream = win32com.client.Dispatch("SAPI.SpMemoryStream")
                fmt = mem_stream.Format
                fmt.Type = 22  # SAFT22kHz16BitMono
                mem_stream.Format = fmt
                voice.AudioOutputStream = mem_stream
                voice.Speak(payload, speak_flags)
                raw_data = bytes(mem_stream.GetData())
                if not raw_data or self._stop_event.is_set():
                    return False

                sample_rate = 22050
                chunk_frames = 882  # 40 ms chunks
                chunk_bytes = chunk_frames * 2
                resolved_out = self._resolve_output_device(sd, output_device)
                with sd.RawOutputStream(
                    samplerate=sample_rate,
                    channels=1,
                    dtype="int16",
                    device=resolved_out,
                ) as out_stream:
                    for offset in range(0, len(raw_data), chunk_bytes):
                        if self._stop_event.is_set():
                            break
                        piece = raw_data[offset : offset + chunk_bytes]
                        if len(piece) % 2:
                            piece = piece[:-1]
                        if not piece:
                            continue
                        if level_cb is not None:
                            samples = struct.unpack(f"<{len(piece) // 2}h", piece)
                            rms = math.sqrt(sum(s * s for s in samples) / len(samples)) / 32768.0
                            level_cb(max(0.0, min(1.0, rms * 4.5)))
                        out_stream.write(piece)
                if level_cb is not None:
                    level_cb(0.0)
                return not self._stop_event.is_set()
            except Exception:
                # Fallback to direct SAPI speaker playback (SVSFlagsAsync = 1)
                voice.Speak(payload, speak_flags | 1)
                while not voice.WaitUntilDone(50):
                    if self._stop_event.is_set():
                        return False
                return True
        except Exception:
            return False
        finally:
            with self._lock:
                self._active_voice = None

    def stop(self) -> None:
        self._stop_event.set()
        with self._lock:
            voice = self._active_voice
            level_cb = self._on_output_level
        if level_cb is not None:
            level_cb(0.0)
        if voice is not None:
            with suppress(Exception):
                # SVSFPurgeBeforeSpeak = 2
                voice.Speak("", 2)  # type: ignore[attr-defined]
