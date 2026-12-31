"""User-initiated Explain screen workflow with explicit payload preview & consent."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from shri.core.cancellation import CancellationToken
from shri.core.errors import ErrorCode, ShriError
from shri.security.redaction import redact_sensitive_text

ExplainTransport = Callable[[str, str, bytes | None, CancellationToken], Awaitable[str]]


@dataclass(frozen=True, slots=True, repr=False)
class ExplainPreview:
    """Editable sanitized preview shown to the user before any transmission."""

    preview_id: str
    provider_id: str
    sanitized_text: str
    include_image: bool
    approved_image: bytes | None = None
    provider_enabled: bool = False


@dataclass(frozen=True, slots=True)
class ExplainOutcome:
    """Result of an Explain request."""

    sent: bool
    provider_id: str
    reply_text: str
    reason: str


class ExplainScreenUseCase:
    """Handles one-shot Explain screen previews with strict consent binding."""

    def __init__(self, transport: ExplainTransport | None = None) -> None:
        self._transport = transport

    def build_preview(
        self,
        *,
        preview_id: str,
        raw_excerpt: str,
        provider_id: str,
        include_image: bool = False,
        approved_image: bytes | None = None,
    ) -> ExplainPreview:
        """Create a sanitized preview; provider is disabled if no transport is wired."""
        sanitized = redact_sensitive_text(raw_excerpt)
        return ExplainPreview(
            preview_id=preview_id,
            provider_id=provider_id,
            sanitized_text=sanitized,
            include_image=include_image and approved_image is not None,
            approved_image=approved_image if include_image else None,
            provider_enabled=self._transport is not None,
        )

    async def submit(
        self,
        *,
        preview: ExplainPreview,
        edited_text: str,
        chosen_provider_id: str,
        confirmed: bool,
        cancellation: CancellationToken,
    ) -> ExplainOutcome:
        """Send only the confirmed payload to the exact chosen provider."""
        if not confirmed:
            return ExplainOutcome(
                sent=False,
                provider_id=chosen_provider_id,
                reply_text="Explain cancelled. Nothing was sent.",
                reason="user_cancelled",
            )

        if chosen_provider_id != preview.provider_id:
            return ExplainOutcome(
                sent=False,
                provider_id=chosen_provider_id,
                reply_text="Provider changed; please confirm the new destination.",
                reason="provider_changed_requires_consent",
            )

        if cancellation.is_cancelled:
            return ExplainOutcome(
                sent=False,
                provider_id=chosen_provider_id,
                reply_text="Explain cancelled before transmission.",
                reason="cancelled",
            )

        if self._transport is None:
            return ExplainOutcome(
                sent=False,
                provider_id=chosen_provider_id,
                reply_text="Provider unavailable in local-only mode. Preview stays local.",
                reason="provider_disabled",
            )

        payload_text = redact_sensitive_text(edited_text)
        if payload_text != edited_text:
            return ExplainOutcome(
                sent=False,
                provider_id=chosen_provider_id,
                reply_text="Review the redacted preview before sending.\n" + payload_text,
                reason="review_required",
            )
        try:
            reply = await self._transport(
                chosen_provider_id,
                payload_text,
                preview.approved_image if preview.include_image else None,
                cancellation,
            )
        except ShriError as exc:
            return ExplainOutcome(
                sent=False,
                provider_id=chosen_provider_id,
                reply_text=f"Explain failed ({exc.code}): {exc.user_message}",
                reason=str(exc.code),
            )
        except Exception as exc:
            return ExplainOutcome(
                sent=False,
                provider_id=chosen_provider_id,
                reply_text=(
                    f"Explain failed ({ErrorCode.PROVIDER_UNAVAILABLE}): {type(exc).__name__}"
                ),
                reason="provider_error",
            )

        if cancellation.is_cancelled:
            return ExplainOutcome(
                sent=False,
                provider_id=chosen_provider_id,
                reply_text="Explain paused/cancelled; late result discarded.",
                reason="late_result_discarded",
            )

        return ExplainOutcome(
            sent=True,
            provider_id=chosen_provider_id,
            reply_text=reply,
            reason="ok",
        )
