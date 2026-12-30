"""Local audio device enumeration (no hardware assumption)."""

from __future__ import annotations

import importlib.util
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class AudioDeviceInfo:
    index: int
    name: str
    max_input_channels: int
    max_output_channels: int


def list_audio_devices() -> list[AudioDeviceInfo]:
    """Enumerate local audio devices if sounddevice is installed; otherwise empty."""
    if importlib.util.find_spec("sounddevice") is None:
        return []
    try:
        import sounddevice as sd

        raw = sd.query_devices()
        return [
            AudioDeviceInfo(
                index=idx,
                name=str(d.get("name", f"device-{idx}")),
                max_input_channels=int(d.get("max_input_channels", 0)),
                max_output_channels=int(d.get("max_output_channels", 0)),
            )
            for idx, d in enumerate(raw)
        ]
    except Exception:
        return []
