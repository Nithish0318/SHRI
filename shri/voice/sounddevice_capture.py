"""Concrete sounddevice 16 kHz mono capture adapter with mute release and device selection."""

from __future__ import annotations

import threading
from contextlib import suppress

from shri.voice.audio import AudioChunk, BoundedAudioQueue


class SoundDeviceCapture:
    """Captures 16 kHz mono PCM16 audio into a BoundedAudioQueue; releases mic on stop."""

    SAMPLE_RATE_HZ = 16000
    BLOCKSIZE = 1280  # 80 ms at 16 kHz (matches openWakeWord 80 ms frame size)

    def __init__(
        self,
        queue: BoundedAudioQueue,
        *,
        device: int | str | None = None,
    ) -> None:
        self._queue = queue
        self._device: int | str | None = device
        self._lock = threading.Lock()
        self._stream: object | None = None
        self._running = False
        self._last_error: str | None = None

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._running and bool(getattr(self._stream, "active", True))

    @property
    def device(self) -> int | str | None:
        with self._lock:
            return self._device

    @property
    def last_error(self) -> str | None:
        with self._lock:
            return self._last_error

    def set_device(self, device: int | str | None) -> bool:
        """Update input device; if currently running, restart cleanly on the new device."""
        was_running = self.is_running
        if was_running:
            self.stop()
        with self._lock:
            self._device = device
        if was_running:
            return self.start()
        return True

    @staticmethod
    def _resolve_device_index(sd: object, device: int | str | None) -> int | str | None:
        if device is None or isinstance(device, int):
            return device
        clean = device.strip()
        if not clean:
            return None
        try:
            devices = sd.query_devices()  # type: ignore[attr-defined]
            for idx, info in enumerate(devices):
                if (
                    int(info.get("max_input_channels", 0)) > 0
                    and str(info.get("name", "")).strip() == clean
                ):
                    return idx
        except Exception:
            pass
        return clean

    def start(self) -> bool:
        with self._lock:
            if self._running and self._stream is not None:
                if getattr(self._stream, "active", True):
                    return True
                with suppress(Exception):
                    self._stream.close()  # type: ignore[attr-defined]
                self._stream = None
                self._running = False
            self._last_error = None
            try:
                import sounddevice as sd

                resolved_device = self._resolve_device_index(sd, self._device)

                def _callback(
                    indata: memoryview, _frames: int, _time: object, _status: object
                ) -> None:
                    self._queue.push(
                        AudioChunk(pcm16_bytes=bytes(indata), sample_rate_hz=self.SAMPLE_RATE_HZ)
                    )

                stream = sd.RawInputStream(
                    samplerate=self.SAMPLE_RATE_HZ,
                    channels=1,
                    dtype="int16",
                    blocksize=self.BLOCKSIZE,
                    device=resolved_device,
                    callback=_callback,
                )
                try:
                    stream.start()
                except Exception:
                    stream.close()
                    raise
                self._stream = stream
                self._running = True
                return True
            except Exception as exc:
                self._stream = None
                self._running = False
                self._last_error = f"Microphone capture failed: {exc}"
                return False

    def stop(self) -> None:
        with self._lock:
            stream = self._stream
            self._stream = None
            self._running = False
        if stream is not None:
            with suppress(Exception):
                stream.stop()  # type: ignore[attr-defined]
            with suppress(Exception):
                stream.close()  # type: ignore[attr-defined]
        self._queue.clear()
