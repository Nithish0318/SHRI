"""Stable error codes and domain exceptions for SHRI."""

from __future__ import annotations

from enum import StrEnum


class ErrorCode(StrEnum):
    """Canonical error codes exposed across layers."""

    DEVICE_UNAVAILABLE = "DeviceUnavailable"
    PERMISSION_DENIED = "PermissionDenied"
    QUOTA_EXCEEDED = "QuotaExceeded"
    VALIDATION_FAILED = "ValidationFailed"
    CANCELLED = "Cancelled"
    TIMEOUT_UNKNOWN = "TimeoutUnknown"
    PROVIDER_UNAVAILABLE = "ProviderUnavailable"
    NOT_FOUND = "NotFound"
    INTERNAL_ERROR = "InternalError"


class ShriError(Exception):
    """Base domain exception with a stable error code and safe user message."""

    def __init__(
        self,
        code: ErrorCode,
        user_message: str,
        detail: str = "",
    ) -> None:
        super().__init__(user_message)
        self.code = code
        self.user_message = user_message
        self.detail = detail
