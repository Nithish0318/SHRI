"""Background voice service coordinating capture, VAD, TinyASR, openWakeWord, TTS & Gemini Live."""

from __future__ import annotations

import asyncio
import threading
import time
from collections import deque
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from typing import Any

from shri.application.execute_tool import ApprovalCallback
from shri.application.handle_request import CommandResponse, RequestHandler
from shri.application.routing import RoutedReply
from shri.config.settings import Settings
from shri.core.models import UserRequest
from shri.core.response import ResponseKind
from shri.core.state import AssistantState
from shri.providers.gemini_live import GeminiLiveSession
from shri.security.approvals import ApprovalTicket
from shri.security.credentials import CredentialVault
from shri.security.policy import PermissionDecision
from shri.services.lifecycle import AssistantController
from shri.voice.audio import BoundedAudioQueue, pcm16_to_float32_mono
from shri.voice.devices import list_audio_devices
from shri.voice.interruption import VoicePipeline
from shri.voice.response_policy import VoiceResponsePolicy
from shri.voice.sounddevice_capture import SoundDeviceCapture
from shri.voice.speech_output import SpeechOutputQueue
from shri.voice.tinyasr import SpeechRecognizer, TinyAsrRecognizer, TranscriptEvent, TranscriptKind
from shri.voice.tts_registry import TtsEngineDescriptor, TtsEngineRegistry
from shri.voice.vad import SilenceEndpointDetector, compute_rms
from shri.voice.wake import OpenWakeWordDetector, WakeGate, WakeWordDetector
from shri.voice.win32_tts import WindowsSapiTts


class VoiceService:
    """Owns the live microphone -> STT/wake -> router -> TTS/speaker loop."""

    def __init__(
        self,
        *,
        controller: AssistantController,
        request_handler: RequestHandler,
        get_settings: Callable[[], Settings],
        vault: CredentialVault | None = None,
        on_route_spoken: Callable[[UserRequest], str | RoutedReply] | None = None,
        on_audio_levels: Callable[[float, float], None] | None = None,
        on_transcript_event: Callable[[str, str, str], None] | None = None,
        on_error: Callable[[str | None], None] | None = None,
        recognizer: SpeechRecognizer | None = None,
        wake_detector: WakeWordDetector | None = None,
        tts_engine: WindowsSapiTts | None = None,
    ) -> None:
        self._controller = controller
        self._request_handler = request_handler
        self._get_settings = get_settings
        self._vault = vault
        self._on_route_spoken = on_route_spoken
        self._on_audio_levels = on_audio_levels
        self._on_transcript_event = on_transcript_event
        self._on_error = on_error

        settings = get_settings()
        self._audio_queue = BoundedAudioQueue(max_chunks=64)
        self._capture = SoundDeviceCapture(
            self._audio_queue,
            device=settings.audio_input_device,
        )
        self._vad = SilenceEndpointDetector(sensitivity=settings.input_sensitivity)
        self._recognizer: SpeechRecognizer = recognizer or TinyAsrRecognizer(
            language=settings.language,
            dll_path=settings.tinyasr_dll_path,
            model_dir=settings.tinyasr_model_dir,
        )
        self._wake_detector: WakeWordDetector = wake_detector or OpenWakeWordDetector(
            model_name_or_path=settings.wake_word_model,
        )
        self._wake_gate = WakeGate(
            enabled=settings.wake_word_enabled,
            microphone_muted=settings.microphone_muted,
            sensitivity=settings.wake_word_sensitivity,
        )
        self._tts_registry = TtsEngineRegistry()
        self._tts_registry.register(
            TtsEngineDescriptor(
                engine_id="win32_sapi",
                display_name="Windows SAPI (Local)",
                supports_pitch=True,
                available=True,
                description="Windows Speech API with female voice selection.",
                factory=lambda **kw: WindowsSapiTts(**kw),
            )
        )
        self._tts_registry.register(
            TtsEngineDescriptor(
                engine_id="neural_local",
                display_name="Neural TTS (Plugin Slot)",
                supports_pitch=True,
                available=False,
                description="Modular slot for future local neural TTS (e.g. Kokoro / Piper).",
                factory=None,
            )
        )
        self._tts_engine = tts_engine or self._tts_registry.create(
            settings.tts_engine,
            voice_name=settings.tts_voice,
            speed=settings.tts_speed,
            volume=settings.tts_volume,
            pitch=settings.tts_pitch,
            female_only=settings.tts_female_only,
            output_device=settings.audio_output_device,
            on_output_level=self._handle_output_level,
        )
        self._speech_output = SpeechOutputQueue(self._tts_engine)
        self._pipeline = VoicePipeline(
            controller=controller,
            handler=request_handler,
            audio_queue=self._audio_queue,
            speech_output=self._speech_output,
            on_route_spoken=on_route_spoken,
        )
        self._gemini_live = GeminiLiveSession(
            enabled=settings.gemini_live_enabled,
            inactivity_timeout_seconds=float(settings.voice_idle_timeout_seconds),
            voice_name=settings.gemini_live_voice,
        )

        self._lock = threading.Lock()
        self._session = 0
        self._wake_wait = False
        self._utterance = False
        self._speech_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="shri-speech")
        self._playing = threading.Event()
        self._echo_until = 0.0
        self._barge_frames: list[list[float]] = []
        self._approval: ApprovalCallback | None = None
        self._preroll: deque[bytes] = deque(maxlen=3)
        self._stop_event = threading.Event()
        self._speech_id = 0
        self._worker_thread: threading.Thread | None = None
        self._live_pcm_buffer = bytearray()
        self._last_activity_mono = time.monotonic()
        self._last_input_level = 0.0
        self._last_peak = 0.0
        self._last_output_level = 0.0
        self._wake_notice: str | None = None

    @property
    def capture(self) -> SoundDeviceCapture:
        return self._capture

    @property
    def speech_output(self) -> SpeechOutputQueue:
        return self._speech_output

    @property
    def pipeline(self) -> VoicePipeline:
        return self._pipeline

    def bind_callbacks(
        self,
        *,
        get_settings: Callable[[], Settings] | None = None,
        on_route_spoken: Callable[[UserRequest], str | RoutedReply] | None = None,
        on_audio_levels: Callable[[float, float], None] | None = None,
        on_transcript_event: Callable[[str, str, str], None] | None = None,
        on_error: Callable[[str | None], None] | None = None,
        approval_callback: ApprovalCallback | None = None,
    ) -> None:
        """Bind runtime UI/settings callbacks after AppContext creation."""
        if get_settings is not None:
            self._get_settings = get_settings
        if on_route_spoken is not None:
            self._on_route_spoken = on_route_spoken
            self._pipeline._on_route_spoken = on_route_spoken
        if on_audio_levels is not None:
            self._on_audio_levels = on_audio_levels
        if on_transcript_event is not None:
            self._on_transcript_event = on_transcript_event
        if on_error is not None:
            self._on_error = on_error
        if approval_callback is not None:
            self._approval = approval_callback
            self._pipeline._approval_callback = self.confirm

    def _handle_output_level(self, level: float) -> None:
        self._last_output_level = max(0.0, min(1.0, float(level)))
        if self._on_audio_levels is not None:
            self._on_audio_levels(self._last_input_level, self._last_output_level)

    def _emit_input_level(self, level: float) -> None:
        self._last_input_level = max(0.0, min(1.0, float(level)))
        if self._on_audio_levels is not None:
            self._on_audio_levels(self._last_input_level, self._last_output_level)

    def apply_settings(self, settings: Settings) -> None:
        """Apply updated voice, wake, VAD, TTS, and Gemini Live settings."""
        if settings.audio_input_device != self._capture.device:
            self._capture.set_device(settings.audio_input_device)
        self._vad.set_sensitivity(settings.input_sensitivity)

        set_lang = getattr(self._recognizer, "set_language", None)
        if callable(set_lang):
            set_lang(settings.language)

        set_wake_model = getattr(self._wake_detector, "set_model", None)
        if callable(set_wake_model):
            set_wake_model(settings.wake_word_model)

        self._wake_gate.enabled = settings.wake_word_enabled
        self._wake_gate.sensitivity = settings.wake_word_sensitivity
        self._wake_gate.microphone_muted = self._controller.permissions.microphone_muted

        self._speech_output.configure(
            voice_name=settings.tts_voice,
            speed=settings.tts_speed,
            volume=settings.tts_volume,
            pitch=settings.tts_pitch,
            female_only=settings.tts_female_only,
            output_device=settings.audio_output_device,
            on_output_level=self._handle_output_level,
        )
        self._gemini_live.enabled = settings.gemini_live_enabled
        self._gemini_live.inactivity_timeout_seconds = float(settings.voice_idle_timeout_seconds)
        self._gemini_live.set_voice(settings.gemini_live_voice)
        if not settings.gemini_live_enabled and self._gemini_live.connected:
            self._gemini_live.disconnect()

    def status(self) -> dict[str, Any]:
        """Return live voice subsystem capabilities and device lists."""
        devices = list_audio_devices()
        inputs = [d.name for d in devices if d.max_input_channels > 0]
        outputs = [d.name for d in devices if d.max_output_channels > 0]

        asr_ok, asr_msg = (True, "ready")
        asr_check = getattr(self._recognizer, "is_available", None)
        if callable(asr_check):
            asr_ok, asr_msg = asr_check()

        wake_ok, wake_msg = (True, "ready")
        wake_check = getattr(self._wake_detector, "is_available", None)
        if callable(wake_check):
            wake_ok, wake_msg = wake_check()

        settings = self._get_settings()
        meta_fn = getattr(self._tts_engine, "list_voice_metadata", None)
        voice_meta = meta_fn() if callable(meta_fn) else []
        resolve_fn = getattr(self._tts_engine, "resolve_voice", None)
        selected_voice, setup_msg = (
            resolve_fn(language=settings.language) if callable(resolve_fn) else (None, None)
        )

        return {
            "capturing": self._capture.is_running,
            "inputDevices": inputs,
            "outputDevices": outputs,
            "voices": self._speech_output.list_voices(),
            "ttsVoices": [v.to_dict() for v in voice_meta],
            "ttsEngines": self._tts_registry.list_engines(),
            "ttsReady": selected_voice is not None or not voice_meta,
            "ttsSelectedVoice": selected_voice.description if selected_voice else None,
            "ttsSetupMessage": setup_msg,
            "geminiLiveVoices": list(GeminiLiveSession.SUPPORTED_FEMININE_VOICES),
            "tinyasrReady": asr_ok,
            "tinyasrStatus": asr_msg,
            "wakeReady": wake_ok,
            "wakeStatus": wake_msg,
            "geminiLiveConnected": self._gemini_live.connected,
        }

    def start_listening(self, *, via_wake_only: bool = False) -> tuple[bool, str | None]:
        if not self._controller.access.has("mic"):
            return False,"Enable microphone access in Settings"
        """Unmute and start microphone capture without duplicating streams."""
        settings = self._get_settings()
        if self._capture.is_running and not self._controller.permissions.microphone_muted:
            return True, None
        self._session += 1
        self._wake_wait = via_wake_only and settings.wake_word_enabled
        self.apply_settings(settings)

        if not self._capture.is_running:
            started = self._capture.start()
            if not started:
                err = self._capture.last_error or "Failed to start microphone capture."
                self._controller.update_permissions(microphone_muted=True)
                self._controller.set_state(AssistantState.ERROR)
                if self._on_error is not None:
                    self._on_error(err)
                return False, err

        self._controller.update_permissions(microphone_muted=False)
        self._wake_gate.microphone_muted = False
        self._last_activity_mono = time.monotonic()

        if (
            settings.gemini_live_enabled
            and settings.provider == "gemini"
            and settings.paid_api_enabled
        ):
            self._gemini_live.connect(time.monotonic(), disclosed_to_user=True)

        if not self._wake_wait:
            self._controller.set_state(AssistantState.LISTENING)
        elif self._controller.state == AssistantState.ERROR:
            self._controller.set_state(AssistantState.IDLE)

        if self._on_error is not None:
            # Surface non-fatal wake model limitation if custom Hey Shri is requested
            wake_check = getattr(self._wake_detector, "is_available", None)
            if settings.wake_word_enabled and callable(wake_check):
                wake_ok, wake_msg = wake_check()
                if not wake_ok:
                    self._on_error(wake_msg)
                else:
                    self._on_error(None)
            else:
                self._on_error(None)

        self._ensure_worker_running()
        return True, None

    def stop_listening(self) -> None:
        """Mute and completely release the microphone stream."""
        self._session += 1
        self._pipeline.cancel_turn()
        self._pipeline.last_search = ""
        self._wake_gate.microphone_muted = True
        self._controller.update_permissions(microphone_muted=True)
        self._capture.stop()
        self._speech_id += 1
        self._playing.clear()
        self._speech_output.interrupt()
        self._reset_turn()
        if self._gemini_live.connected:
            self._gemini_live.disconnect()
        self._emit_input_level(0.0)
        if self._controller.state in (
            AssistantState.LISTENING,
            AssistantState.SPEAKING,
            AssistantState.PROCESSING,
        ):
            self._controller.set_state(AssistantState.IDLE)

    def interrupt(self, reason: str = "barge_in") -> None:
        self._pipeline.interrupt(reason)
        self._reset_turn()

    def _ensure_worker_running(self) -> None:
        with self._lock:
            if self._worker_thread is not None and self._worker_thread.is_alive():
                return
            self._stop_event.clear()
            self._worker_thread = threading.Thread(
                target=self._run_loop,
                name="shri-voice-worker",
                daemon=True,
            )
            self._worker_thread.start()

    def shutdown(self) -> None:
        self._stop_event.set()
        self.stop_listening()
        with self._lock:
            t = self._worker_thread
            self._worker_thread = None
        if t is not None and t.is_alive():
            t.join(timeout=2.5)
        self._speech_pool.shutdown(wait=True, cancel_futures=True)
        close_fn = getattr(self._recognizer, "close", None)
        if callable(close_fn) and not (t and t.is_alive()):
            close_fn()

    def _reset_turn(self) -> None:
        self._utterance = False
        self._preroll.clear()
        self._barge_frames.clear()
        self._vad.reset()
        self._live_pcm_buffer.clear()
        self._recognizer.reset()

    def _active(self, session: int) -> bool:
        return (
            session == self._session
            and not self._stop_event.is_set()
            and not self._controller.permissions.microphone_muted
            and self._capture.is_running
        )

    def _listen(self, session: int) -> None:
        if self._active(session) and not self._wake_wait and not self._playing.is_set():
            self._last_activity_mono = time.monotonic()
            self._controller.set_state(AssistantState.LISTENING)

    def confirm(self, ticket: ApprovalTicket) -> bool | PermissionDecision | str:
        session = self._session
        if not self._approval or not self._active(session):
            return False
        settings = self._get_settings()
        if settings.tts_enabled:
            with suppress(Exception):
                self._speech_output.enqueue(
                    VoiceResponsePolicy.speech(ResponseKind.CONFIRMATION_REQUIRED, ""),
                    language=settings.language,
                )
        if not self._active(session):
            return False
        try:
            decision = self._approval(ticket)
            return decision if self._active(session) else False
        finally:
            self._audio_queue.clear()

    def _speak(self, session: int, text: str, language: str, speech_id: int) -> None:
        try:
            if self._active(session) and speech_id == self._speech_id:
                self._speech_output.enqueue(text, language=language)
        except Exception:
            if self._on_error:
                self._on_error("Voice playback failed.")
        finally:
            if self._playing.is_set() and speech_id == self._speech_id:
                self._echo_until = time.monotonic() + 0.18
                self._audio_queue.clear()
                self._playing.clear()
                self._listen(session)

    def _dispatch_reply(
        self, user_text: str, response: CommandResponse, provider_id: str, session: int
    ) -> None:
        if not self._active(session):
            return
        settings = self._get_settings()
        kind = (
            ResponseKind.CLARIFICATION_REQUIRED if response.needs_clarification else response.kind
        )
        if self._on_transcript_event:
            self._on_transcript_event(user_text, response.reply_text, provider_id)
        if kind != ResponseKind.ACTION_ERROR and self._on_error:
            self._on_error(None)
        if kind == ResponseKind.ACTION_ERROR and self._on_error:
            self._on_error("Request didn't complete. Check the conversation for details.")
        speech = VoiceResponsePolicy.speech(kind, response.reply_text)
        if settings.tts_enabled and speech and self._active(session):
            self._audio_queue.clear()
            self._playing.set()
            self._controller.set_state(AssistantState.SPEAKING)
            self._speech_id += 1
            self._speech_pool.submit(
                self._speak, session, speech, settings.language, self._speech_id
            )

    def _handle_end_of_turn(self, settings: Settings) -> None:
        session = self._session
        try:
            finish = getattr(self._recognizer, "finish_utterance", None)
            events: list[TranscriptEvent] = finish() if callable(finish) else []
            event = next(
                (e for e in events if e.kind == TranscriptKind.END_OF_TURN and e.text.strip()), None
            )
            if not self._active(session):
                return
            native = (
                settings.gemini_live_enabled
                and self._gemini_live.connected
                and settings.provider == "gemini"
                and settings.paid_api_enabled
                and self._vault is not None
            )
            if not event and not native:
                return
            self._controller.set_state(AssistantState.PROCESSING)
            response = self._pipeline.handle_transcript(event, local_only=native) if event else None
            if response and response.request_id == "voice-stop":
                self.stop_listening()
                return
            if native and self._vault and (not response or not response.handled_locally):
                if not self._active(session):
                    return
                # Request text so the same policy can screen it before any audio is played.
                reply, _ = self._gemini_live.stream_audio_turn_sync(
                    bytes(self._live_pcm_buffer),
                    api_key=self._vault.get_secret("gemini_api_key") or "",
                    monotonic_time=time.monotonic(),
                )
                response = CommandResponse("live", reply, False)
            if response:
                provider = "local_commands" if response.handled_locally else settings.provider
                self._dispatch_reply(
                    event.text if event else "[Voice]", response, provider, session
                )
        finally:
            self._reset_turn()
            self._listen(session)

    def _frame(self, samples: list[float], pcm: bytes, settings: Settings) -> None:
        rms = compute_rms(samples)
        self._last_peak = max(map(abs, samples), default=0.0)
        self._emit_input_level(rms)
        now = time.monotonic()
        if self._playing.is_set() or self._speech_output.is_speaking:
            # Suppress speaker frames before VAD. Require sustained near-field speech.
            if rms < max(0.16, self._vad.threshold * 2, self._last_output_level * 0.5):
                self._barge_frames.clear()
                return
            self._barge_frames.append(samples)
            if len(self._barge_frames) < 2:
                return
            frames = self._barge_frames[:]
            self._speech_id += 1
            self._playing.clear()
            self.interrupt("barge_in")
            self._barge_frames.clear()
            self._listen(self._session)
            samples = frames[0] + frames[1]
        elif now < self._echo_until:
            return
        else:
            self._barge_frames.clear()
        if self._wake_wait:
            if self._wake_gate.process_frame(self._wake_detector, samples, now):
                self._wake_wait = False
                self._listen(self._session)
            return
        vad = self._vad.process(samples)
        if vad.is_speech:
            self._last_activity_mono = now
        if vad.speech_started and self._preroll:
            prefix = b"".join(self._preroll)
            self._preroll.clear()
            samples = pcm16_to_float32_mono(prefix) + samples
            pcm = prefix + pcm
        elif not self._utterance and not vad.in_utterance:
            self._preroll.append(pcm)
        if vad.in_utterance or vad.speech_started or vad.end_of_turn:
            self._utterance = True
            if self._gemini_live.connected:
                self._live_pcm_buffer.extend(pcm)
            self._recognizer.accept_audio(samples)
        if vad.end_of_turn:
            self._handle_end_of_turn(settings)
        elif self._utterance and not vad.in_utterance:
            self._reset_turn()

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            session = self._session
            try:
                if self._controller.permissions.microphone_muted:
                    self._stop_event.wait(0.05)
                    continue
                if not self._capture.is_running:
                    self.stop_listening()
                    if self._on_error:
                        self._on_error("Microphone disconnected.")
                    continue
                settings = self._get_settings()
                timeout = settings.voice_idle_timeout_seconds
                if (
                    timeout
                    and not self._playing.is_set()
                    and not self._utterance
                    and time.monotonic() - self._last_activity_mono >= timeout
                ):
                    self.stop_listening()
                    continue
                chunks = self._audio_queue.pop_all()
                if not chunks:
                    self._stop_event.wait(0.025)
                for chunk in chunks:
                    if not self._active(session):
                        break
                    samples = pcm16_to_float32_mono(chunk.pcm16_bytes)
                    if samples:
                        self._frame(samples, chunk.pcm16_bytes, settings)
            except (Exception, asyncio.CancelledError) as exc:
                with suppress(Exception):
                    self._reset_turn()
                self._listen(session)
                if self._on_error and not isinstance(exc, asyncio.CancelledError):
                    with suppress(Exception):
                        self._on_error("Voice request failed. Please try again.")
                self._stop_event.wait(0.05)

    def test_microphone(self, duration_seconds: float = 1.5) -> dict[str, Any]:
        if not self._controller.access.has("mic"):
            raise ValueError("Enable microphone access in Settings")
        """Record a short live mic sample on the selected input device and report RMS/peak."""
        import sounddevice as sd

        settings = self._get_settings()
        was_running = self._capture.is_running
        if was_running:
            # Read the live meter without opening another input stream.
            return {
                "ok": True,
                "device": settings.audio_input_device or "System Default",
                "rms": self._last_input_level,
                "peak": self._last_peak,
            }

        frames = max(1600, int(16000 * max(0.3, min(5.0, duration_seconds))))
        resolved = SoundDeviceCapture._resolve_device_index(sd, settings.audio_input_device)
        try:
            recording = sd.rec(
                frames,
                samplerate=16000,
                channels=1,
                dtype="int16",
                device=resolved,
            )
            sd.wait()
            raw = recording.tobytes()
            samples = pcm16_to_float32_mono(raw)
            rms = compute_rms(samples)
            peak = max((abs(s) for s in samples), default=0.0)
            self._emit_input_level(rms)
            return {
                "ok": True,
                "device": settings.audio_input_device or "System Default",
                "samples": len(samples),
                "rms": round(rms, 4),
                "peak": round(peak, 4),
            }
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
        finally:
            self._emit_input_level(0.0)

    def test_speaker(self, text: str | None = None) -> dict[str, Any]:
        """Play a short local TTS test phrase on the selected speaker device."""
        settings = self._get_settings()
        self._speech_output.configure(
            voice_name=settings.tts_voice,
            speed=settings.tts_speed,
            volume=settings.tts_volume,
            pitch=settings.tts_pitch,
            female_only=settings.tts_female_only,
            output_device=settings.audio_output_device,
            on_output_level=self._handle_output_level,
        )
        phrase = text or f"Hello {settings.owner}. SHRI female voice preview is working."
        ok = self._speech_output.enqueue(phrase, language=settings.language)
        err = getattr(self._tts_engine, "last_error", None)
        selected = getattr(self._tts_engine, "last_selected_voice", None)
        if not ok and err:
            return {
                "ok": False,
                "error": err,
                "device": settings.audio_output_device or "System Default",
                "voice": selected or settings.tts_voice or "None",
            }
        return {
            "ok": ok,
            "device": settings.audio_output_device or "System Default",
            "voice": selected or settings.tts_voice or "Auto (Female)",
        }
