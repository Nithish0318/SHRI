"""Concrete sounddevice 16 kHz mono capture adapter with mute release."""

from __future__ import annotations

import threading

from shri.voice.audio import AudioChunk, BoundedAudioQueue


class SoundDeviceCapture:
    """Captures 16 kHz mono PCM16 audio into a BoundedAudioQueue; releases mic on stop."""

    SAMPLE_RATE_HZ = 16000

    def __init__(self, queue: BoundedAudioQueue) -> None:
        self._queue = queue
        self._lock = threading.Lock()
        self._stream: object | None = None
        self._running = False

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._running

    def start(self) -> bool:
        with self._lock:
            if self._running:
                return True
            try:
                import sounddevice as sd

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
                    callback=_callback,
                )
                stream.start()
                self._stream = stream
                self._running = True
                return True
            except Exception:
                self._stream = None
                self._running = False
                return False

    def stop(self) -> None:
        with self._lock:
            stream = self._stream
            self._stream = None
            self._running = False
        if stream is not None:
            try:
                stream.stop()  # type: ignore[attr-defined]
                stream.close()  # type: ignore[attr-defined]
            except Exception:
                pass
        self._queue.clear()
