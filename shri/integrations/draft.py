"""Draft-only communication helper (never sends without explicit approval)."""

from __future__ import annotations

from pathlib import Path

from pydantic import Field

from shri.core.models import ActionStatus
from shri.security.policy import RiskLevel
from shri.tools.registry import StrictToolArgs, ToolSpec


class PrepareDraftArgs(StrictToolArgs):
    channel: str = Field(default="email", max_length=30)
    recipient: str = Field(min_length=1, max_length=200)
    subject: str = Field(default="", max_length=200)
    body: str = Field(min_length=1, max_length=4000)
    attachment_path: str | None = Field(default=None, max_length=512)


def build_prepare_draft_tool() -> ToolSpec:
    def _preview(args: StrictToolArgs) -> str:
        assert isinstance(args, PrepareDraftArgs)
        att = f" [attachment: {Path(args.attachment_path).name}]" if args.attachment_path else ""
        return (f"Prepare {args.channel} draft "
         f"to {args.recipient}{att}: {args.subject or '(no subject)'}")

    def _execute(args: StrictToolArgs) -> tuple[ActionStatus, str, str]:
        assert isinstance(args, PrepareDraftArgs)
        if args.attachment_path and not Path(args.attachment_path).exists():
            return ActionStatus.FAILED, "attachment_missing", "Attachment file does not exist."
        att_info = f" | Attachment: {args.attachment_path}" if args.attachment_path else ""
        return (
            ActionStatus.VERIFIED,
            f"draft_ready:{args.channel}:{args.recipient}",
            f"Draft prepared (not sent) for {args.recipient} via {args.channel}. "
            f"Subject: '{args.subject}'{att_info}\n{args.body}",
        )

    return ToolSpec(
        name="prepare_draft",
        description="Prepare an email or message draft for review without sending.",
        args_model=PrepareDraftArgs,
        risk=RiskLevel.MEDIUM_RISK,
        category="communication_draft",
        timeout_seconds=10.0,
        preview=_preview,
        execute=_execute,
    )
