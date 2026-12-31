"""Brokered tool execution with validation, centralized risk policy, and deduplication."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from concurrent.futures import CancelledError, ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeoutError

from shri.core.cancellation import CancellationToken, checkpoint, guard
from shri.core.models import ActionResult, ActionStatus
from shri.security.approvals import ApprovalBroker
from shri.security.permission_manager import ApprovalCallback as ApprovalCallback
from shri.security.permission_manager import PermissionManager
from shri.security.policy import RiskLevel
from shri.tools.registry import StrictToolArgs, ToolRegistry, ToolSpec

TargetResolver = Callable[[], str]


class ToolExecutor:
    """Executes validated tools through the centralized PermissionManager and ledger."""

    def __init__(
        self,
        registry: ToolRegistry,
        broker: ApprovalBroker,
        target_resolver: TargetResolver | None = None,
        permission_manager: PermissionManager | None = None,
        cleanup: Callable[[], None] | None = None,
        initialize: Callable[[], None] | None = None,
    ) -> None:
        self._inflight: set[tuple[str, str]] = set()
        self._inflight_lock = threading.Lock()
        self._closing = threading.Event()
        self._locks = [threading.Lock() for _ in range(127)]
        self._cleanup = cleanup
        self._registry = registry
        self._broker = broker
        self._target_resolver = target_resolver or (lambda: "local_desktop")
        self._permission_manager = permission_manager or PermissionManager(broker=broker)
        self._executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="shri-fg-tool", initializer=initialize
        )

    @property
    def permission_manager(self) -> PermissionManager:
        return self._permission_manager

    def execute_request(
        self,
        *,
        request_id: str,
        source: str,
        tool_name: str,
        raw_args: dict[str, object],
        cancellation: CancellationToken,
        approval_callback: ApprovalCallback | None = None,
        explicit_user_request: bool = True,
    ) -> ActionResult:
        """Validate, authorize via centralized policy, execute, and record a tool call."""
        with self._locks[hash(request_id) % len(self._locks)]:
            return self._execute(
                request_id=request_id,
                source=source,
                tool_name=tool_name,
                raw_args=raw_args,
                cancellation=cancellation,
                approval_callback=approval_callback,
                explicit_user_request=explicit_user_request,
            )

    def _execute(
        self,
        *,
        request_id: str,
        source: str,
        tool_name: str,
        raw_args: dict[str, object],
        cancellation: CancellationToken,
        approval_callback: ApprovalCallback | None = None,
        explicit_user_request: bool = True,
    ) -> ActionResult:
        """Validate, authorize via centralized policy, execute, and record a tool call."""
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

        preview_text = spec.preview(validated_args)
        auth = self._permission_manager.authorize(
            request_id=request_id,
            source=source,
            tool_id=tool_name,
            arguments=normalized_args,
            target=self._target_resolver,
            cancellation=cancellation,
            preview_text=preview_text,
            approval_callback=approval_callback,
            explicit_user_request=explicit_user_request,
            fallback_risk=spec.risk,
        )
        if not auth.allowed:
            status = ActionStatus.CANCELLED if cancellation.is_cancelled else ActionStatus.DENIED
            summary = (
                f"Action '{tool_name}' is disabled by security policy."
                if auth.reason == "blocked_policy"
                else f"Denied {tool_name}: {auth.reason}."
            )
            result = ActionResult(
                request_id=request_id,
                tool_id=tool_name,
                status=status,
                evidence=auth.reason,
                summary=summary,
            )
            self._broker.record_outcome(result)
            return result

        return self._run_with_timeout(
            request_id=request_id,
            spec=spec,
            validated_args=validated_args,
            effective_risk=auth.evaluation.risk,
            cancellation=cancellation,
        )

    def _run_with_timeout(
        self,
        *,
        request_id: str,
        spec: ToolSpec,
        validated_args: StrictToolArgs,
        effective_risk: RiskLevel,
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

        deadline = time.monotonic() + spec.timeout_seconds
        access = self.permission_manager.access
        generation = access.generation

        def stopped() -> bool:
            return (
                generation != access.generation
                or cancellation.is_cancelled
                or self._closing.is_set()
                or time.monotonic() >= deadline
            )

        def run() -> tuple[ActionStatus, str, str]:
            with guard(stopped):
                checkpoint()
                if not self.permission_manager.access.allows(
                    spec.name, validated_args.model_dump()
                ):
                    return ActionStatus.DENIED, "revoked", "Access revoked."
                status, evidence, summary = spec.execute(validated_args)
                if spec.verify and status in {ActionStatus.SUBMITTED, ActionStatus.VERIFIED}:
                    checkpoint()
                    verified, proof = spec.verify(validated_args)
                    if not verified:
                        return ActionStatus.UNKNOWN, proof, "Could not verify the action."
                    return ActionStatus.VERIFIED, proof, summary
                return status, evidence, summary

        identity = (spec.name, validated_args.model_dump_json())

        def release_slot() -> None:
            with self._inflight_lock:
                self._inflight.discard(identity)

        with self._inflight_lock:
            if identity in self._inflight and spec.name not in {
                "system_status",
                "ui_inspect",
                "search_files",
            }:
                duplicate = ActionResult(
                    request_id=request_id,
                    tool_id=spec.name,
                    status=ActionStatus.UNKNOWN,
                    evidence="in_progress",
                    summary="Already running. Check the result before retrying.",
                )
                self._broker.record_outcome(duplicate)
                return duplicate
            self._inflight.add(identity)
        try:
            future = self._executor.submit(run)
        except RuntimeError:
            release_slot()
            raise
        future.add_done_callback(lambda _: release_slot())

        def cancel_pending() -> None:
            future.cancel()

        cancellation.on_cancel(cancel_pending)
        try:
            while not future.done() and not stopped():
                try:
                    future.result(timeout=0.04)
                except FuturesTimeoutError:
                    continue
            if stopped():
                raise CancelledError
            status, evidence, summary = future.result()
        except (CancelledError, FuturesTimeoutError):
            queued = future.cancel()
            if cancellation.is_cancelled or self._closing.is_set():
                result = ActionResult(
                    request_id=request_id,
                    tool_id=spec.name,
                    status=ActionStatus.CANCELLED if queued else ActionStatus.UNKNOWN,
                    evidence="cancelled",
                    summary="Cancelled."
                    if queued
                    else "Interrupted. Check the result before retrying.",
                )
                self._broker.record_outcome(result)
                return result
            unknown_status = (
                ActionStatus.FAILED
                if queued and effective_risk == RiskLevel.LOW_RISK
                else ActionStatus.UNKNOWN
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
        self._closing.set()
        if self._cleanup:
            self._executor.submit(self._cleanup)
            self._cleanup = None
        self._executor.shutdown(wait=True)
