"""Brokered tool execution with validation, one-use approval, and deduplication."""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeoutError

from shri.core.cancellation import CancellationToken
from shri.core.models import ActionResult, ActionStatus
from shri.security.approvals import ApprovalBroker, ApprovalTicket
from shri.security.policy import RiskLevel
from shri.tools.registry import StrictToolArgs, ToolRegistry, ToolSpec

ApprovalCallback = Callable[[ApprovalTicket], bool]
TargetResolver = Callable[[], str]


class ToolExecutor:
    """Executes validated tools through the permission broker and deduplication ledger."""

    def __init__(
        self,
        registry: ToolRegistry,
        broker: ApprovalBroker,
        target_resolver: TargetResolver | None = None,
    ) -> None:
        self._registry = registry
        self._broker = broker
        self._target_resolver = target_resolver or (lambda: "local_desktop")
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="shri-fg-tool")

    def execute_request(
        self,
        *,
        request_id: str,
        source: str,
        tool_name: str,
        raw_args: dict[str, object],
        cancellation: CancellationToken,
        approval_callback: ApprovalCallback | None = None,
    ) -> ActionResult:
        """Validate, authorize, execute, and record a tool call."""
        existing = self._broker.get_recorded_outcome(request_id)
        if existing is not None:
            return existing

        if cancellation.is_cancelled:
            result = ActionResult(
                request_id=request_id,
                tool_id=tool_name,
                status=ActionStatus.CANCELLED,
                evidence="cancelled_before_start",
                summary=f"Cancelled {tool_name}.",
            )
            self._broker.record_outcome(result)
            return result

        spec: ToolSpec = self._registry.get(tool_name)
        validated_args: StrictToolArgs = self._registry.validate_args(tool_name, raw_args)
        normalized_args = validated_args.model_dump(mode="json")

        if spec.risk == RiskLevel.BLOCKED:
            result = ActionResult(
                request_id=request_id,
                tool_id=tool_name,
                status=ActionStatus.DENIED,
                evidence="blocked_policy",
                summary=f"Action '{tool_name}' is blocked by security policy.",
            )
            self._broker.record_outcome(result)
            return result

        if spec.risk == RiskLevel.APPROVAL_REQUIRED:
            target = self._target_resolver()
            preview_text = spec.preview(validated_args)
            ticket = self._broker.create_ticket(
                request_id=request_id,
                tool_id=tool_name,
                source=source,
                target=target,
                arguments=normalized_args,
                preview_text=preview_text,
            )
            approved = approval_callback(ticket) if approval_callback is not None else False
            if not approved:
                return self._broker.deny_ticket(ticket.approval_id, request_id, tool_name)

            # Revalidate foreground target immediately before execution.
            current_target = self._target_resolver()
            ok, reason = self._broker.consume_approval(
                ticket.approval_id,
                current_target=current_target,
                tool_id=tool_name,
                arguments=normalized_args,
                cancellation=cancellation,
            )
            if not ok:
                status = (
                    ActionStatus.CANCELLED if cancellation.is_cancelled else ActionStatus.DENIED
                )
                result = ActionResult(
                    request_id=request_id,
                    tool_id=tool_name,
                    status=status,
                    evidence=reason,
                    summary=f"Not executed: {reason}.",
                )
                self._broker.record_outcome(result)
                return result

        return self._run_with_timeout(
            request_id=request_id,
            spec=spec,
            validated_args=validated_args,
            cancellation=cancellation,
        )

    def _run_with_timeout(
        self,
        *,
        request_id: str,
        spec: ToolSpec,
        validated_args: StrictToolArgs,
        cancellation: CancellationToken,
    ) -> ActionResult:
        if cancellation.is_cancelled:
            result = ActionResult(
                request_id=request_id,
                tool_id=spec.name,
                status=ActionStatus.CANCELLED,
                evidence="cancelled_before_execute",
                summary=f"Cancelled {spec.name}.",
            )
            self._broker.record_outcome(result)
            return result

        future = self._executor.submit(spec.execute, validated_args)
        try:
            status, evidence, summary = future.result(timeout=spec.timeout_seconds)
        except FuturesTimeoutError:
            # A timeout after a write is an unknown outcome; record it so it is never replayed.
            unknown_status = (
                ActionStatus.FAILED if spec.risk == RiskLevel.SAFE_READ else ActionStatus.UNKNOWN
            )
            result = ActionResult(
                request_id=request_id,
                tool_id=spec.name,
                status=unknown_status,
                evidence=f"timeout_after_{spec.timeout_seconds}s",
                summary=(
                    f"{spec.name} timed out; outcome unknown. Inspect before retrying."
                    if unknown_status == ActionStatus.UNKNOWN
                    else f"{spec.name} timed out."
                ),
            )
            self._broker.record_outcome(result)
            return result
        except Exception as exc:
            result = ActionResult(
                request_id=request_id,
                tool_id=spec.name,
                status=ActionStatus.FAILED,
                evidence=type(exc).__name__,
                summary=f"{spec.name} failed ({type(exc).__name__}).",
            )
            self._broker.record_outcome(result)
            return result

        result = ActionResult(
            request_id=request_id,
            tool_id=spec.name,
            status=status,
            evidence=evidence,
            summary=summary,
        )
        self._broker.record_outcome(result)
        return result

    def shutdown(self) -> None:
        """Stop the serialized foreground executor."""
        self._executor.shutdown(wait=True, cancel_futures=True)
