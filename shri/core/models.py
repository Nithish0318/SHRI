"""Shared domain request, response, provider, and action models."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum

from shri.core.cancellation import CancellationToken
from shri.core.errors import ErrorCode


class RequestOrigin(StrEnum):
    """Distinguishes how a request entered SHRI."""

    TYPED = "typed"
    SPOKEN = "spoken"
    AI_TOOL = "ai_tool"
    SYSTEM = "system"
    WEB_CONTENT = "web_content"
    OCR_TEXT = "ocr_text"
    SCREEN_CONTENT = "screen_content"


class ActionStatus(StrEnum):
    """Verified outcome states for tool execution."""

    DENIED = "denied"
    CANCELLED = "cancelled"
    SUBMITTED = "submitted"
    VERIFIED = "verified"
    AMBIGUOUS = "ambiguous"
    UNKNOWN = "unknown"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class UserRequest:
    """Explicit user or system request entering the application layer."""

    request_id: str
    origin: RequestOrigin
    text: str
    locale: str = "Tanglish"
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    cancellation: CancellationToken = field(default_factory=CancellationToken)


@dataclass(frozen=True, slots=True)
class ProviderCapability:
    """Declared capabilities of an intelligence provider."""

    provider_id: str
    text: bool = True
    image: bool = False
    tools: bool = False
    native_audio: bool = False
    offline: bool = False
    billing_type: str = "free_local"  # "free_local" | "paid_api" | "subscription"


@dataclass(frozen=True, slots=True, repr=False)
class ProviderRequest:
    """Sanitized request sent to a provider adapter."""

    request_id: str
    capability: str
    context_text: str
    approved_image: bytes | None = None
    allowed_tool_names: tuple[str, ...] = ()
    cancellation: CancellationToken = field(default_factory=CancellationToken)


@dataclass(frozen=True, slots=True)
class ProviderEvent:
    """Base streaming event emitted by a provider."""

    request_id: str


@dataclass(frozen=True, slots=True)
class TextDeltaEvent(ProviderEvent):
    delta: str


@dataclass(frozen=True, slots=True)
class ToolProposalEvent(ProviderEvent):
    tool_name: str
    arguments: dict[str, object]


@dataclass(frozen=True, slots=True)
class UsageReportEvent(ProviderEvent):
    input_tokens: int | None = None
    output_tokens: int | None = None
    estimated_cost_usd: float | None = None


@dataclass(frozen=True, slots=True)
class ProviderCompletedEvent(ProviderEvent):
    full_text: str


@dataclass(frozen=True, slots=True)
class ProviderFailedEvent(ProviderEvent):
    code: ErrorCode
    message: str


@dataclass(frozen=True, slots=True)
class ActionResult:
    """Outcome of a brokered tool execution."""

    request_id: str
    tool_id: str
    status: ActionStatus
    evidence: str
    summary: str
    error_code: str = ""
    retry_safe: bool = False
    data: dict[str, object] = field(default_factory=dict)
