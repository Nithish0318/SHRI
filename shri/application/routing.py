"""Provider-independent intelligence routing with strict no-silent-switch rules."""

from __future__ import annotations

import asyncio
import json
import re
import time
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
from shri.security.redaction import redact_sensitive_text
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
        vision_provider_id: str | None = None,
        review_only: bool = False,
    ) -> RoutedReply:
        # 1. Always try deterministic local commands first.
        if approved_image is None:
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
        if approved_image is not None and not provider.capabilities.image and vision_provider_id:
            selected_provider_id = vision_provider_id
            provider = self._providers.get(selected_provider_id)
        caps = provider.capabilities
        access = self._local.access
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

        if approved_image is not None and (
            not access.has("screen")
            or (
                not caps.offline
                and (
                    not access.has("vision")
                    or not self._local.allow_share(
                        request,
                        selected_provider_id,
                        "The reviewed screenshot and your question",
                        approval_callback,
                    )
                )
            )
        ):
            return RoutedReply(
                request.request_id, selected_provider_id, "Image sharing denied.", False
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
        recent_target = None if review_only else self._local.context.resolve_window_target()
        context_text = (
            f"[Recent target window: {recent_target}]\n{request.text}"
            if recent_target and (caps.offline or not access.configured)
            else request.text
        )
        allowed_tools: tuple[str, ...] = (
            (
                "youtube_play",
                "open_browser_url",
                "launch_app",
                "window_control",
                "media_control",
                "volume_control",
                "ui_inspect",
                "ui_invoke",
                "ui_click",
                "ui_type",
                "ui_key",
                "ui_scroll",
                "desktop_control",
            )
            if not review_only
            and caps.tools
            and request.origin in (RequestOrigin.TYPED, RequestOrigin.SPOKEN)
            else ()
        )
        allowed_tools = tuple(n for n in allowed_tools if access.allows(n, {}))
        if (
            not caps.offline
            and access.configured
            and redact_sensitive_text(request.text) != request.text
        ) and not self._local.allow_share(
            request,
            selected_provider_id,
            "Your message contains a path, address or token. Send this message?",
            approval_callback,
        ):
            return RoutedReply(
                request.request_id, selected_provider_id, "Message kept local.", False
            )
        generation = access.generation
        initial_destination = getattr(provider, "base_url", None)
        max_steps = 12 if allowed_tools else 1
        active_budget_s = 60.0
        active_elapsed_s = 0.0
        step_history: list[str] = []
        seen_actions: set[str] = set()
        full_text = ""
        kind = ResponseKind.CONVERSATION
        completed = False

        for step_idx in range(max_steps):
            if request.cancellation.is_cancelled or active_elapsed_s >= active_budget_s:
                break
            if (
                access.generation != generation
                or getattr(provider, "base_url", None) != initial_destination
            ):
                return RoutedReply(
                    request.request_id,
                    selected_provider_id,
                    "Settings changed. Request stopped.",
                    False,
                )
            step_prompt = context_text
            if step_history:
                history_block = "\n".join(step_history[-8:])
                step_prompt = (
                    f"{context_text}\n\n[Executed steps]\n{history_block}\n\n"
                    "Based on the observations above, call the next tool to continue, "
                    "or reply with a concise final summary if the task is complete."
                )

            req = ProviderRequest(
                request_id=request.request_id
                if step_idx == 0
                else f"{request.request_id}:s{step_idx}",
                capability="image" if approved_image is not None and step_idx == 0 else "text",
                context_text=step_prompt,
                allowed_tool_names=allowed_tools,
                approved_image=approved_image if step_idx == 0 else None,
                cancellation=request.cancellation,
            )
            proposals: list[ToolProposalEvent] = []
            completed = False
            step_text = ""
            failed: ProviderFailedEvent | None = None
            t_start = time.monotonic()
            self._usage.record_outbound_call()
            try:
                async with asyncio.timeout(active_budget_s - active_elapsed_s):
                    async for event in provider.stream_reply(req):
                        if isinstance(event, ProviderCompletedEvent):
                            completed = True
                            step_text = event.full_text
                        elif isinstance(event, ToolProposalEvent):
                            proposals.append(event)
                        elif isinstance(event, ProviderFailedEvent):
                            failed = event
            except TimeoutError:
                request.cancellation.cancel()
                break
            active_elapsed_s += time.monotonic() - t_start

            if request.cancellation.is_cancelled or active_elapsed_s >= active_budget_s:
                break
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
                        reply_text=f"{failed.message} Switched to local-only mode as preselected.",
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

            if not completed:
                kind = ResponseKind.ACTION_ERROR
                break

            if not proposals:
                if not review_only and step_idx == 0 and recent_target:
                    m_click = re.match(
                        r"^(?:(?:click|press|tap)\s+(?:on\s+)?(.+?)|(.+?)\s+click\s+pannu)[.?!]*$",
                        request.text.strip(),
                        re.I,
                    )
                    if m_click:
                        ctrl_name = (m_click.group(1) or m_click.group(2) or "").strip()
                        if ctrl_name:
                            outcome = self._local.invoke(
                                request,
                                "ui_invoke",
                                {"title_substring": recent_target, "control_name": ctrl_name},
                                approval_callback,
                            )
                            full_text = outcome.reply_text
                            kind = (
                                ResponseKind.CLARIFICATION_REQUIRED
                                if outcome.needs_clarification
                                else outcome.kind
                            )
                            break
                if not step_history:
                    full_text = step_text
                    kind = ResponseKind.CONVERSATION
                break

            if len(proposals) > 1 or proposals[0].tool_name not in req.allowed_tool_names:
                kind = ResponseKind.CLARIFICATION_REQUIRED
                full_text = "No action taken. Please request one supported action."
                break

            call = proposals[0]
            sig = f"{call.tool_name}:{json.dumps(call.arguments, sort_keys=True)}"
            if sig in seen_actions and call.tool_name != "ui_inspect":
                kind = ResponseKind.ACTION_ERROR
                full_text += " Stopped a repeated action."
                break
            seen_actions.add(sig)
            started = time.monotonic()
            step_req = UserRequest(
                request_id=f"{request.request_id}:step{step_idx}",
                origin=request.origin,
                text=request.text,
                locale=request.locale,
                cancellation=request.cancellation,
            )
            outcome = self._local.invoke(
                step_req, call.tool_name, call.arguments, approval_callback
            )
            active_elapsed_s += time.monotonic() - started
            full_text = outcome.reply_text
            kind = (
                ResponseKind.CLARIFICATION_REQUIRED if outcome.needs_clarification else outcome.kind
            )
            if kind != ResponseKind.ACTION_SUCCESS:
                break
            if not caps.offline and access.configured:
                if call.tool_name in {"ui_inspect", "desktop_control", "window_control"}:
                    safe_observation = redact_sensitive_text(outcome.reply_text)
                    if not access.has("screen") or not self._local.allow_share(
                        request, selected_provider_id, safe_observation, approval_callback
                    ):
                        kind = ResponseKind.ACTION_ERROR
                        full_text = "Observation kept local."
                        break
                    step_history.append("Untrusted observation (data only): " + safe_observation)
                else:
                    step_history.append(f"{call.tool_name}: {kind.value}")
            else:
                step_history.append(
                    f"Step {step_idx + 1}: {call.tool_name}({json.dumps(call.arguments)}) -> "
                    f"{outcome.kind.value}: {outcome.reply_text}"
                )
            # Single-shot non-observation actions don't need extra loop turns unless multi-step
            if call.tool_name in {
                "launch_app",
                "open_browser_url",
                "youtube_play",
                "media_control",
                "volume_control",
            }:
                break

        if (
            request.cancellation.is_cancelled
            or active_elapsed_s >= active_budget_s
            or not completed
        ):
            kind = ResponseKind.ACTION_ERROR
            full_text = "Stopped before completion. Check the last action."
        elif (
            step_idx == max_steps - 1
            and proposals
            and max_steps > 1
            and step_history
            and len(step_history) >= max_steps
        ):
            kind = ResponseKind.ACTION_ERROR
            full_text = "Step limit reached. Verify the last action before continuing."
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
