"""Modular TTS engine registry and metadata-driven female voice selection."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

MISSING_FEMALE_VOICE_MESSAGE = (
    "No compatible female Windows TTS voice is installed. "
    "Install a female voice pack (e.g., Microsoft Zira, Heera, or Neerja) in "
    "Windows Settings > Time & language > Speech."
)

# Windows LCID hex codes -> normalized BCP-47 & display language names
_LCID_LANGUAGE_MAP: dict[str, tuple[str, str]] = {
    "409": ("en-US", "English"),
    "809": ("en-GB", "English"),
    "4009": ("en-IN", "English"),
    "c09": ("en-AU", "English"),
    "1009": ("en-CA", "English"),
    "449": ("ta-IN", "Tamil"),
    "495": ("ta-LK", "Tamil"),
}


def decode_windows_lcid(lcid_hex: str) -> tuple[str, str]:
    """Map a Windows speech LCID hex string (e.g. '409', '449') to (bcp47, language_name)."""
    clean = lcid_hex.strip().lower().lstrip("0x")
    if clean in _LCID_LANGUAGE_MAP:
        return _LCID_LANGUAGE_MAP[clean]
    return (clean or "unknown", "Unknown")


@dataclass(frozen=True, slots=True)
class TtsVoiceInfo:
    """Metadata for an installed or neural TTS voice."""

    id: str
    name: str
    description: str
    gender: str  # "female" | "male" | "unknown"
    language_code: str
    language_name: str
    engine_id: str = "win32_sapi"
    source: str = "sapi"

    @property
    def is_female(self) -> bool:
        return self.gender.strip().lower() == "female"

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "gender": self.gender,
            "languageCode": self.language_code,
            "languageName": self.language_name,
            "engineId": self.engine_id,
            "source": self.source,
            "isFemale": self.is_female,
        }


def select_female_voice(
    voices: list[TtsVoiceInfo],
    *,
    preferred_language: str = "Tanglish",
    requested_voice: str | None = None,
    female_only: bool = True,
) -> tuple[TtsVoiceInfo | None, str | None]:
    """Select a compatible voice using metadata and language preference (never blind index 0/1)."""
    if not voices:
        return None, MISSING_FEMALE_VOICE_MESSAGE

    req = (requested_voice or "").strip().lower()
    if req:
        for v in voices:
            if (
                req == v.id.lower()
                or req == v.name.lower()
                or req in v.description.lower()
            ):
                if female_only and not v.is_female:
                    # Reject male override when female_only is enforced; fall through to female auto-select
                    break
                return v, None

    candidates = [v for v in voices if v.is_female] if female_only else list(voices)
    if not candidates:
        return None, MISSING_FEMALE_VOICE_MESSAGE

    # Language preference scoring: Tamil -> ta-*, English/Tanglish -> en-*
    pref_lang = preferred_language.strip().lower()
    want_tamil = pref_lang == "tamil"

    def _score(v: TtsVoiceInfo) -> tuple[int, int, int]:
        lang_code = v.language_code.lower()
        lang_name = v.language_name.lower()
        if want_tamil:
            lang_match = 2 if (lang_code.startswith("ta") or "tamil" in lang_name) else (
                1 if (lang_code.startswith("en") or "english" in lang_name) else 0
            )
        else:
            lang_match = 2 if (lang_code.startswith("en") or "english" in lang_name) else 0
        # Prefer classic SAPI desktop tokens when COM SAPI is used, then OneCore
        source_rank = 2 if v.source == "sapi" else (1 if v.source == "neural" else 0)
        return (lang_match, 1 if v.is_female else 0, source_rank)

    best = max(candidates, key=_score)
    return best, None


@dataclass(frozen=True, slots=True)
class TtsEngineDescriptor:
    """Registered TTS engine metadata for modular swapping."""

    engine_id: str
    display_name: str
    supports_pitch: bool
    available: bool
    description: str
    factory: Callable[..., Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.engine_id,
            "displayName": self.display_name,
            "supportsPitch": self.supports_pitch,
            "available": self.available,
            "description": self.description,
        }


class TtsEngineRegistry:
    """Modular registry for local/neural TTS engines."""

    def __init__(self) -> None:
        self._engines: dict[str, TtsEngineDescriptor] = {}

    def register(self, descriptor: TtsEngineDescriptor) -> None:
        self._engines[descriptor.engine_id] = descriptor

    def get(self, engine_id: str) -> TtsEngineDescriptor | None:
        return self._engines.get(engine_id)

    def list_engines(self) -> list[dict[str, Any]]:
        return [desc.to_dict() for desc in self._engines.values()]

    def create(self, engine_id: str, **kwargs: Any) -> Any:
        desc = self._engines.get(engine_id)
        if desc is None or not desc.available or desc.factory is None:
            fallback = self._engines.get("win32_sapi")
            if fallback is not None and fallback.factory is not None:
                return fallback.factory(**kwargs)
            raise ValueError(f"TTS engine '{engine_id}' is not available")
        return desc.factory(**kwargs)
