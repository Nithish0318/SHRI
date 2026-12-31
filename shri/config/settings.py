"""Validated application settings and runtime directory resolution."""

from __future__ import annotations

import json
import os
from importlib import resources
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

LanguageChoice = Literal["Tanglish", "Tamil", "English"]
ProviderChoice = Literal["local_commands", "ollama", "gemini", "openai", "chatgpt_plan", "custom"]
MonitoringModeChoice = Literal["off", "basic", "smart", "intelligent"]
ThemeChoice = Literal["digital-soul", "neural-orb", "living-universe"]
QualityChoice = Literal["auto", "low", "medium", "high"]

_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


def is_loopback_url(raw_url: str) -> bool:
    """Return True if raw_url is empty or targets localhost / 127.0.0.1 / ::1."""
    clean = raw_url.strip()
    if not clean:
        return True
    host = (urlparse(clean).hostname or "").lower()
    return host in _LOOPBACK_HOSTS


class AppearanceSettings(BaseModel):
    """Validated UI appearance preferences."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    theme: ThemeChoice = "digital-soul"
    quality: QualityChoice = "auto"
    motion_speed: float = Field(default=1.0, ge=0.5, le=2.0)
    reduced_motion: bool = False
    accent_override: str | None = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")
    floating_widget: bool = False


def get_runtime_data_dir() -> Path:
    """Return the writable runtime directory outside the source tree."""
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        return Path(local_app_data) / "SHRI"
    return Path.home() / ".local" / "share" / "SHRI"


def load_default_settings_dict() -> dict[str, object]:
    """Load default settings from packaged defaults.json."""
    text = resources.files("shri.config").joinpath("defaults.json").read_text(encoding="utf-8")
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("defaults.json must contain a JSON object")
    return data


class Settings(BaseModel):
    """Validated user configuration for SHRI."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    owner: str = Field(min_length=1, max_length=80)
    assistant: str = Field(min_length=1, max_length=80)
    timezone: str = "Asia/Kolkata"
    language: LanguageChoice = "Tanglish"
    provider: ProviderChoice = "local_commands"
    paid_api_enabled: bool = False
    cloud_fallback: bool = False
    microphone_muted: bool = True
    wake_word_enabled: bool = False
    wake_word_model: str = "hey_jarvis"
    wake_word_sensitivity: float = Field(default=0.5, ge=0.05, le=0.95)
    audio_input_device: str | None = None
    audio_output_device: str | None = None
    input_sensitivity: float = Field(default=0.5, ge=0.05, le=1.0)
    tts_enabled: bool = True
    tts_engine: str = "win32_sapi"
    tts_voice: str | None = None
    tts_speed: float = Field(default=1.0, ge=0.5, le=2.0)
    tts_volume: float = Field(default=0.9, ge=0.0, le=1.0)
    tts_pitch: int = Field(default=0, ge=-10, le=10)
    tts_female_only: bool = True
    voice_timeout_version: int = 2
    voice_idle_timeout_seconds: int = Field(default=0, ge=0, le=600)
    tinyasr_dll_path: str | None = None
    tinyasr_model_dir: str | None = None
    gemini_live_enabled: bool = False
    gemini_live_voice: str = "Aoede"
    monitoring_mode: MonitoringModeChoice = "off"
    monitoring_session_minutes: int = Field(default=15, ge=1, le=120)
    capture_interval_seconds: int = Field(default=2, ge=1, le=60)
    save_screen_content: bool = False
    save_chat_history: bool = False
    approved_folders: list[str] = Field(default_factory=list)
    launch_at_login: bool = False
    tally_enabled: bool = False
    tally_endpoint: str = "http://127.0.0.1:9000"
    custom_model_url: str = Field(default="", max_length=512)
    custom_model_name: str = Field(default="", max_length=200)
    appearance: AppearanceSettings = Field(default_factory=AppearanceSettings)

    @field_validator("custom_model_url")
    @classmethod
    def validate_custom_model_url(cls, value: str) -> str:
        clean = value.strip()
        if not clean:
            return ""
        parsed = urlparse(clean)
        if (
            parsed.username is not None
            or parsed.query
            or parsed.fragment
            or "\\" in clean
            or any(c.isspace() for c in clean)
        ):
            raise ValueError("Use an endpoint without credentials, parameters or fragments")
        scheme = parsed.scheme.lower()
        host = (parsed.hostname or "").lower()
        if not host:
            raise ValueError("Custom model URL must include a valid host")
        is_loopback = host in {"localhost", "127.0.0.1", "::1"}
        if scheme == "https":
            return clean
        if scheme == "http" and is_loopback:
            return clean
        raise ValueError(
            "Custom model URL must use https:// (http:// is allowed only for localhost/127.0.0.1)"
        )

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"Unknown timezone: {value}") from exc
        return value

    @model_validator(mode="after")
    def validate_combinations(self) -> Settings:
        if self.cloud_fallback and not self.paid_api_enabled:
            raise ValueError("cloud_fallback requires paid_api_enabled=true")
        if self.provider in ("gemini", "openai") and not self.paid_api_enabled:
            raise ValueError(f"provider '{self.provider}' requires paid_api_enabled=true")
        return self

    def with_startup_safety(self) -> Settings:
        """Return a copy enforcing safe startup defaults (mic muted, monitoring off)."""
        return self.model_copy(update={"microphone_muted": True, "monitoring_mode": "off"})


class SettingsStore:
    """Loads, validates, persists, and resets settings JSON."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path or (get_runtime_data_dir() / "settings.json")

    @property
    def path(self) -> Path:
        return self._path

    def load(self) -> Settings:
        """Load settings from disk, creating defaults if missing."""
        defaults = load_default_settings_dict()
        if not self._path.exists():
            settings = Settings.model_validate(defaults)
            self.save(settings)
            return settings.with_startup_safety()

        raw = json.loads(self._path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("settings.json must contain a JSON object")
        merged = {**defaults, **raw}
        # Only migrate the previous factory timeout. Explicit values saved by
        # the new Settings panel (including 120 seconds) carry the version.
        if "voice_timeout_version" not in raw and raw.get("voice_idle_timeout_seconds") == 120:
            merged["voice_idle_timeout_seconds"] = 0
        # Safely migrate or recover corrupted appearance settings without losing other preferences.
        if "appearance" in merged:
            try:
                AppearanceSettings.model_validate(merged["appearance"])
            except Exception:
                merged["appearance"] = defaults.get("appearance", {})
        settings = Settings.model_validate(merged)
        return settings.with_startup_safety()

    def save(self, settings: Settings) -> None:
        """Persist validated settings to disk atomically."""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self._path.with_suffix(".tmp")
        tmp_path.write_text(
            json.dumps(settings.model_dump(mode="json"), indent=2) + "\n",
            encoding="utf-8",
        )
        tmp_path.replace(self._path)

    def reset(self) -> Settings:
        """Reset settings to defaults and persist them."""
        settings = Settings.model_validate(load_default_settings_dict())
        self.save(settings)
        return settings
