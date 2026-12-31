"""TinyASR speech recognition contract and ctypes FFI bridge (English, Tamil, Tanglish)."""

from __future__ import annotations

import contextlib
import ctypes
import json
import os
import threading
import time
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any, Protocol

from shri.config.settings import get_runtime_data_dir


class TranscriptKind(StrEnum):
    PARTIAL = "partial"
    COMMITTED = "committed"
    END_OF_TURN = "end_of_turn"


@dataclass(frozen=True, slots=True)
class TranscriptEvent:
    """Speech recognition output; only COMMITTED/END_OF_TURN may trigger requests."""

    kind: TranscriptKind
    text: str
    language: str
    latency_ms: float = 0.0

    @property
    def is_executable(self) -> bool:
        return self.kind in (TranscriptKind.COMMITTED, TranscriptKind.END_OF_TURN)


class SpeechRecognizer(Protocol):
    """Contract for TinyASR or compatible local ASR engines."""

    def accept_audio(self, float_samples_16k: list[float]) -> list[TranscriptEvent]: ...
    def reset(self) -> None: ...


def _default_voice_dir() -> Path:
    return get_runtime_data_dir() / "voice"


def resolve_tinyasr_paths(
    dll_path: str | None = None,
    model_dir: str | None = None,
) -> tuple[Path, Path]:
    """Resolve tinyasr.dll and models directory from explicit config, env, or runtime dir."""
    resolved_dll: Path
    env_dll = os.environ.get("SHRI_TINYASR_DLL")
    if dll_path and dll_path.strip():
        resolved_dll = Path(dll_path.strip())
    elif env_dll and env_dll.strip():
        resolved_dll = Path(env_dll.strip())
    else:
        resolved_dll = _default_voice_dir() / "tinyasr.dll"

    resolved_models: Path
    env_models = os.environ.get("SHRI_TINYASR_MODELS")
    if model_dir and model_dir.strip():
        resolved_models = Path(model_dir.strip())
    elif env_models and env_models.strip():
        resolved_models = Path(env_models.strip())
    else:
        resolved_models = _default_voice_dir() / "models"

    return resolved_dll, resolved_models


class TinyAsrRecognizer:
    """ctypes FFI bridge to dkaraush/tinyasr supporting English, Tamil, and Tanglish."""

    EN_MODEL = "en-es-it-pt.tzf"
    TA_MODEL = "ta-te-kn-ml.tzf"
    VAD_MODEL = "silero_vad.onnx"
    LID_MODEL = "tinylid.bin"

    def __init__(
        self,
        *,
        language: str = "Tanglish",
        dll_path: str | None = None,
        model_dir: str | None = None,
        threads: int = 2,
    ) -> None:
        self._language = language
        self._dll_path_override = dll_path
        self._model_dir_override = model_dir
        self._threads = max(1, int(threads))
        self._lock = threading.Lock()
        self._lib: ctypes.CDLL | None = None
        self._models: dict[str, ctypes.c_void_p] = {}
        self._lid_model: ctypes.c_void_p | None = None
        self._session: ctypes.c_void_p | None = None
        self._active_code: str = "en"
        self._committed_parts: list[str] = []
        self._utterance_buffer: list[float] = []
        self._utterance_start: float | None = None
        self._last_error: str | None = None

    @property
    def language(self) -> str:
        return self._language

    @property
    def last_error(self) -> str | None:
        return self._last_error

    def set_language(self, language: str) -> None:
        with self._lock:
            if language != self._language:
                self._language = language
                self._close_session_locked()
                self._committed_parts.clear()
                self._utterance_buffer.clear()
                self._utterance_start = None

    def is_available(self) -> tuple[bool, str]:
        dll_path, model_dir = resolve_tinyasr_paths(
            self._dll_path_override, self._model_dir_override
        )
        if not dll_path.exists():
            return False, f"TinyASR DLL not found at {dll_path}. Run scripts/setup_voice.ps1."
        vad_path = model_dir / self.VAD_MODEL
        if not vad_path.exists():
            return False, f"Silero VAD model not found at {vad_path}. Run scripts/setup_voice.ps1."
        if not (model_dir / self.EN_MODEL).exists() and not (model_dir / self.TA_MODEL).exists():
            return (
                False,
                f"No TinyASR .tzf models found in {model_dir}. Run scripts/setup_voice.ps1.",
            )
        return True, "ready"

    def _ensure_loaded_locked(self) -> bool:
        if self._lib is not None and self._models:
            return True
        ok, reason = self.is_available()
        if not ok:
            self._last_error = reason
            return False
        dll_path, model_dir = resolve_tinyasr_paths(
            self._dll_path_override, self._model_dir_override
        )
        try:
            lib = ctypes.CDLL(str(dll_path))
            lib.tinyasr_version.restype = ctypes.c_uint32
            lib.tinyasr_load_file.argtypes = [
                ctypes.c_char_p,
                ctypes.c_char_p,
                ctypes.c_char_p,
                ctypes.c_size_t,
            ]
            lib.tinyasr_load_file.restype = ctypes.c_void_p
            lib.tinyasr_free.argtypes = [ctypes.c_void_p]
            lib.tinyasr_set_threads.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
            lib.tinyasr_session_new.argtypes = [
                ctypes.c_void_p,
                ctypes.c_char_p,
                ctypes.c_void_p,
                ctypes.c_uint32,
                ctypes.c_int,
                ctypes.c_char_p,
                ctypes.c_size_t,
            ]
            lib.tinyasr_session_new.restype = ctypes.c_void_p
            lib.tinyasr_session_push.argtypes = [
                ctypes.c_void_p,
                ctypes.POINTER(ctypes.c_float),
                ctypes.c_size_t,
            ]
            lib.tinyasr_session_push.restype = ctypes.c_char_p
            lib.tinyasr_session_finish.argtypes = [ctypes.c_void_p]
            lib.tinyasr_session_finish.restype = ctypes.c_char_p
            lib.tinyasr_session_free.argtypes = [ctypes.c_void_p]

            lib.tinylid_load.argtypes = [ctypes.c_char_p, ctypes.c_size_t]
            lib.tinylid_load.restype = ctypes.c_void_p
            lib.tinylid_free.argtypes = [ctypes.c_void_p]
            lib.tinylid_detect.argtypes = [
                ctypes.c_void_p,
                ctypes.POINTER(ctypes.c_float),
                ctypes.c_size_t,
                ctypes.c_char_p,
                ctypes.c_char_p,
                ctypes.c_size_t,
                ctypes.POINTER(ctypes.c_float),
            ]
            lib.tinylid_detect.restype = ctypes.c_int32

            vad_path = model_dir / self.VAD_MODEL
            err_buf = ctypes.create_string_buffer(512)
            loaded: dict[str, ctypes.c_void_p] = {}
            for code, filename in (("en", self.EN_MODEL), ("ta", self.TA_MODEL)):
                m_path = model_dir / filename
                if m_path.exists():
                    ptr = lib.tinyasr_load_file(
                        str(m_path).encode("utf-8"),
                        str(vad_path).encode("utf-8"),
                        err_buf,
                        len(err_buf),
                    )
                    if ptr:
                        lib.tinyasr_set_threads(ptr, self._threads)
                        loaded[code] = ctypes.c_void_p(ptr)
            if not loaded:
                self._last_error = (
                    f"Failed to load TinyASR model: {err_buf.value.decode('utf-8', 'replace')}"
                )
                return False

            lid_path = model_dir / self.LID_MODEL
            if lid_path.exists():
                lid_bytes = lid_path.read_bytes()
                lid_ptr = lib.tinylid_load(lid_bytes, len(lid_bytes))
                if lid_ptr:
                    self._lid_model = ctypes.c_void_p(lid_ptr)

            self._lib = lib
            self._models = loaded
            self._last_error = None
            return True
        except Exception as exc:
            self._last_error = f"TinyASR load error: {exc}"
            return False

    def _pick_lang_code_locked(self, samples_16k: list[float]) -> str:
        if self._language == "Tamil" and "ta" in self._models:
            return "ta"
        if self._language == "English" and "en" in self._models:
            return "en"
        # Tanglish: use tinylid when both en and ta are loaded and we have enough speech (~0.6s+).
        if (
            self._language == "Tanglish"
            and "en" in self._models
            and "ta" in self._models
            and self._lid_model is not None
            and self._lib is not None
            and len(samples_16k) >= 9600
        ):
            arr = (ctypes.c_float * len(samples_16k))(*samples_16k)
            out_lang = ctypes.create_string_buffer(32)
            prob = ctypes.c_float(0.0)
            rc = self._lib.tinylid_detect(
                self._lid_model,
                arr,
                len(samples_16k),
                b"en,ta",
                out_lang,
                len(out_lang),
                ctypes.byref(prob),
            )
            if rc == 1 and prob.value >= 0.55:
                detected = out_lang.value.decode("utf-8", "replace").strip()
                if detected in self._models:
                    return detected
        return "en" if "en" in self._models else next(iter(self._models))

    def _ensure_session_locked(self, lang_code: str) -> bool:
        if self._session is not None:
            return True
        if self._lib is None or lang_code not in self._models:
            return False
        err_buf = ctypes.create_string_buffer(512)
        sess = self._lib.tinyasr_session_new(
            self._models[lang_code],
            lang_code.encode("utf-8"),
            None,
            0,  # default beam=4
            0,
            err_buf,
            len(err_buf),
        )
        if not sess:
            self._last_error = err_buf.value.decode("utf-8", "replace")
            return False
        self._session = ctypes.c_void_p(sess)
        self._active_code = lang_code
        return True

    def _close_session_locked(self) -> None:
        if self._session is not None and self._lib is not None:
            with contextlib.suppress(Exception):
                self._lib.tinyasr_session_free(self._session)
        self._session = None

    @staticmethod
    def _words_to_text(words: list[dict[str, Any]]) -> str:
        parts: list[str] = []
        for w in words:
            t = str(w.get("text", "")).strip()
            if t:
                parts.append(t)
        return " ".join(parts).strip()

    def _parse_events_locked(self, raw_json: bytes | None) -> list[TranscriptEvent]:
        if not raw_json:
            return []
        try:
            payload = json.loads(raw_json.decode("utf-8", "replace"))
        except Exception:
            return []
        if not isinstance(payload, list):
            return []

        events: list[TranscriptEvent] = []
        now = time.monotonic()
        latency = (now - self._utterance_start) * 1000.0 if self._utterance_start else 0.0
        for item in payload:
            if not isinstance(item, dict):
                continue
            ev_type = item.get("type")
            if ev_type == "commit":
                text = self._words_to_text(item.get("words", []))
                if text:
                    self._committed_parts.append(text)
                    events.append(
                        TranscriptEvent(
                            kind=TranscriptKind.COMMITTED,
                            text=text,
                            language=self._language,
                            latency_ms=latency,
                        )
                    )
            elif ev_type == "replace":
                text = self._words_to_text(item.get("words", []))
                self._committed_parts = [text] if text else []
            elif ev_type == "partial":
                open_txt = self._words_to_text(item.get("open", []))
                tail_txt = self._words_to_text(item.get("tail", []))
                partial = " ".join(p for p in (open_txt, tail_txt) if p).strip()
                if partial:
                    events.append(
                        TranscriptEvent(
                            kind=TranscriptKind.PARTIAL,
                            text=partial,
                            language=self._language,
                            latency_ms=latency,
                        )
                    )
        return events

    def accept_audio(self, float_samples_16k: list[float]) -> list[TranscriptEvent]:
        if not float_samples_16k:
            return []
        with self._lock:
            if not self._ensure_loaded_locked():
                return []
            if self._utterance_start is None:
                self._utterance_start = time.monotonic()
            self._utterance_buffer.extend(float_samples_16k)
            if self._session is None:
                # For Tanglish, buffer ~0.6s first so tinylid can pick en vs ta; otherwise
                # start immediately.
                if self._language == "Tanglish" and len(self._utterance_buffer) < 9600:
                    return []
                code = self._pick_lang_code_locked(self._utterance_buffer)
                if not self._ensure_session_locked(code):
                    return []
                samples_to_push = self._utterance_buffer
            else:
                samples_to_push = float_samples_16k

            arr = (ctypes.c_float * len(samples_to_push))(*samples_to_push)
            raw = self._lib.tinyasr_session_push(self._session, arr, len(samples_to_push))  # type: ignore[union-attr]
            return self._parse_events_locked(raw)

    def finish_utterance(self) -> list[TranscriptEvent]:
        """Finalize current utterance and emit END_OF_TURN if any speech was transcribed."""
        with self._lock:
            if not self._ensure_loaded_locked():
                return []
            events: list[TranscriptEvent] = []
            if self._session is None and self._utterance_buffer:
                code = self._pick_lang_code_locked(self._utterance_buffer)
                if self._ensure_session_locked(code):
                    arr = (ctypes.c_float * len(self._utterance_buffer))(*self._utterance_buffer)
                    assert self._lib is not None
                    raw = self._lib.tinyasr_session_push(
                        self._session, arr, len(self._utterance_buffer)
                    )
                    events.extend(self._parse_events_locked(raw))

            if self._session is not None and self._lib is not None:
                raw_finish = self._lib.tinyasr_session_finish(self._session)
                events.extend(self._parse_events_locked(raw_finish))

            full_text = " ".join(p for p in self._committed_parts if p).strip()
            latency = (
                (time.monotonic() - self._utterance_start) * 1000.0
                if self._utterance_start
                else 0.0
            )
            self._close_session_locked()
            self._committed_parts.clear()
            self._utterance_buffer.clear()
            self._utterance_start = None
            if full_text:
                events.append(
                    TranscriptEvent(
                        kind=TranscriptKind.END_OF_TURN,
                        text=full_text,
                        language=self._language,
                        latency_ms=latency,
                    )
                )
            return events

    def reset(self) -> None:
        with self._lock:
            self._close_session_locked()
            self._committed_parts.clear()
            self._utterance_buffer.clear()
            self._utterance_start = None

    def close(self) -> None:
        with self._lock:
            self._close_session_locked()
            if self._lib is not None:
                for ptr in self._models.values():
                    with contextlib.suppress(Exception):
                        self._lib.tinyasr_free(ptr)
                if self._lid_model is not None:
                    with contextlib.suppress(Exception):
                        self._lib.tinylid_free(self._lid_model)
            self._models.clear()
            self._lid_model = None
            self._lib = None
