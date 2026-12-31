"""Provider-independent intelligence routing with strict no-silent-switch rules."""

from __future__ import annotations

from dataclasses import dataclass

from shri.application.handle_request import CommandResponse, RequestHandler
from shri.core.errors import ErrorCode
from shri.core.models import (
    ProviderCompletedEvent,
    ProviderFailedEvent,
    ProviderRequest,
    RequestOrigin,
    ToolProposalEvent,
    UserRequest,
)
from shri.core.ports import IntelligenceProvider
from shri.core.response import ResponseKind
from shri.providers.registry import ProviderRegistry
from shri.security.permission_manager import ApprovalCallback
from shri.services.usage import UsageRecord, UsageTracker


@dataclass(frozen=True, slots=True)
class RoutedReply:
    """Outcome of routing a user request through local commands or a provider."""

    request_id: str
    provider_id: str
    reply_text: str
    handled_locally: bool
    budget_warning: str | None = None
    offered_local_fallback: bool = False
    kind: ResponseKind = ResponseKind.ACTION_ERROR


class IntelligenceRouter:
    """Routes deterministic local commands first, then the user-selected capable provider."""

    def __init__(
        self,
        *,
        local_handler: RequestHandler,
        providers: ProviderRegistry,
        usage_tracker: UsageTracker,
    ) -> None:
        self._local = local_handler
        self._providers = providers
        self._usage = usage_tracker

    async def route(
        self,
        request: UserRequest,
        *,
        selected_provider_id: str,
        paid_api_enabled: bool,
        auto_local_fallback: bool = False,
        approval_callback: ApprovalCallback | None = None,
        approved_image: bytes | None = None,
    ) -> RoutedReply:
        # 1. Always try deterministic local commands first.
        local_resp: CommandResponse = self._local.handle(
            request,
            approval_callback=approval_callback,
            allow_ambiguous_clarification=(selected_provider_id == "local_commands"),
        )
        if local_resp.handled_locally:
            return RoutedReply(
                request_id=request.request_id,
                provider_id="local_commands",
                reply_text=local_resp.reply_text,
                kind=ResponseKind.CLARIFICATION_REQUIRED
                if local_resp.needs_clarification
                else local_resp.kind,
                handled_locally=True,
            )

        # 2. Check provider capability and paid-mode consent.
        provider: IntelligenceProvider = self._providers.get(selected_provider_id)
        caps = provider.capabilities
        if caps.billing_type == "paid_api" and not paid_api_enabled:
            return RoutedReply(
                request_id=request.request_id,
                provider_id=selected_provider_id,
                reply_text=(
                    f"Provider '{selected_provider_id}' requires paid_api_enabled=true. "
                    "Staying offline."
                ),
                handled_locally=False,
                offered_local_fallback=True,
            )

        if approved_image is not None and not caps.image:
            return RoutedReply(
                request_id=request.request_id,
                provider_id=selected_provider_id,
                reply_text=(
                    f"Provider '{selected_provider_id}' does not support image input. "
                    "Select a capable provider or send text only."
                ),
                handled_locally=False,
            )

        budget_warn: str | None = None
        if caps.billing_type == "paid_api":
            allowed, budget_msg = self._usage.can_use_paid_provider()
            if not allowed:
                return RoutedReply(
                    request_id=request.request_id,
                    provider_id=selected_provider_id,
                    reply_text=f"Blocked: {budget_msg}. Local commands remain available.",
                    handled_locally=False,
                    offered_local_fallback=True,
                )
            if budget_msg != "ok":
                budget_warn = budget_msg

        # 3. Stream from selected provider (never silently switch to another paid provider).
        req = ProviderRequest(
            request_id=request.request_id,
            capability="image" if approved_image is not None else "text",
            context_text=request.text,
            allowed_tool_names=(
                "youtube_play",
                "open_browser_url",
                "launch_app",
                "window_control",
                "media_control",
                "volume_control",
            )
            if selected_provider_id == "chatgpt_plan"
            and request.origin in (RequestOrigin.TYPED, RequestOrigin.SPOKEN)
            and approved_image is None
            else (),
            approved_image=approved_image,
            cancellation=request.cancellation,
        )
        proposals: list[ToolProposalEvent] = []
        completed = False
        full_text = ""
        failed: ProviderFailedEvent | None = None
        self._usage.record_outbound_call()
        async for event in provider.stream_reply(req):
            if isinstance(event, ProviderCompletedEvent):
                completed = True
                full_text = event.full_text
            elif isinstance(event, ToolProposalEvent):
                proposals.append(event)
            elif isinstance(event, ProviderFailedEvent):
                failed = event

        if failed is not None:
            self._usage.record(
                UsageRecord(
                    provider_id=selected_provider_id,
                    model_id=selected_provider_id,
                    duration_ms=0.0,
                    estimated_cost_usd=None,
                    error_code=str(failed.code),
                )
            )
            if auto_local_fallback and selected_provider_id != "local_commands":
                return RoutedReply(
                    request_id=request.request_id,
                    provider_id="local_commands",
                    reply_text=(f"{failed.message} Switched to local-only mode as preselected."),
                    handled_locally=True,
                    offered_local_fallback=True,
                )
            return RoutedReply(
                request_id=request.request_id,
                provider_id=selected_provider_id,
                reply_text=f"{failed.message} (No silent provider switch performed.)",
                handled_locally=False,
                offered_local_fallback=(failed.code != ErrorCode.CANCELLED),
            )

        kind = ResponseKind.CONVERSATION if completed else ResponseKind.ACTION_ERROR
        if proposals:
            if (
                completed
                and len(proposals) == 1
                and proposals[0].tool_name in req.allowed_tool_names
            ):
                call = proposals[0]
                outcome = self._local.invoke(
                    request, call.tool_name, call.arguments, approval_callback
                )
                full_text = outcome.reply_text
                kind = (
                    ResponseKind.CLARIFICATION_REQUIRED
                    if outcome.needs_clarification
                    else outcome.kind
                )
            else:
                kind = ResponseKind.CLARIFICATION_REQUIRED
                full_text = "No action taken. Please request one supported action."

        self._usage.record(
            UsageRecord(
                provider_id=selected_provider_id,
                model_id=selected_provider_id,
                duration_ms=0.0,
                estimated_cost_usd=0.0 if caps.billing_type == "free_local" else None,
            )
        )
        return RoutedReply(
            request_id=request.request_id,
            provider_id=selected_provider_id,
            reply_text=full_text,
            handled_locally=False,
            budget_warning=budget_warn,
            kind=kind,
        )
