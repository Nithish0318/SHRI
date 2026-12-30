"""Assistant lifecycle states and independent permission state."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class AssistantState(StrEnum):
    """Explicit assistant operational states."""

    STARTING = "STARTING"
    IDLE = "IDLE"
    LISTENING = "LISTENING"
    PROCESSING = "PROCESSING"
    SPEAKING = "SPEAKING"
    WAITING_APPROVAL = "WAITING_APPROVAL"
    EXECUTING = "EXECUTING"
    OFFLINE = "OFFLINE"
    ERROR = "ERROR"


@dataclass(frozen=True, slots=True)
class PermissionState:
    """Independent privacy and capability toggles."""

    microphone_muted: bool = True
    monitoring_mode: str = "off"
    cloud_enabled: bool = False
