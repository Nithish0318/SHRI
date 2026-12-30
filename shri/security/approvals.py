"""One-use expiring approval broker and deduplication ledger."""

from __future__ import annotations

import hashlib
import json
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from shri.core.cancellation import CancellationToken
from shri.core.models import ActionResult, ActionStatus
from shri.core.ports import Clock, SystemClock


def compute_argument_digest(tool_id: str, target: str, arguments: dict[str, object]) -> str:
    """Compute a deterministic SHA-256 digest of tool, target, and validated arguments."""
    payload = json.dumps(
        {"tool_id": tool_id, "target": target, "arguments": arguments},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class ApprovalTicket:
    """One-use approval token bound to exact request, target, and argument digest."""

    approval_id: str
    request_id: str
    tool_id: str
    source: str
    target: str
    argument_digest: str
    preview_text: str
    expires_at: datetime
    risk_level: str = "medium_risk"
    scope_key: str = ""
    allowed_decisions: tuple[str, ...] = (
        "allow_once",
        "allow_session",
        "allow_always_scope",
        "deny",
    )


class ApprovalBroker:
    """Manages one-use expiring approvals and action deduplication."""

    DEFAULT_TTL_SECONDS = 30

    def __init__(self, clock: Clock | None = None, ttl_seconds: int = DEFAULT_TTL_SECONDS) -> None:
        self._clock = clock or SystemClock()
        self._ttl_seconds = ttl_seconds
        self._lock = threading.RLock()
        self._pending: dict[str, ApprovalTicket] = {}
        self._ledger: dict[str, ActionResult] = {}

    def create_ticket(
        self,
        *,
        request_id: str,
        tool_id: str,
        source: str,
        target: str,
        arguments: dict[str, object],
        preview_text: str,
        risk_level: str = "medium_risk",
        scope_key: str = "",
        allowed_decisions: tuple[str, ...] = (
            "allow_once",
            "allow_session",
            "allow_always_scope",
            "deny",
        ),
    ) -> ApprovalTicket:
        """Issue a pending approval ticket valid for 30 seconds."""
        now = self._clock.now()
        digest = compute_argument_digest(tool_id, target, arguments)
        ticket = ApprovalTicket(
            approval_id=uuid.uuid4().hex[:16],
            request_id=request_id,
            tool_id=tool_id,
            source=source,
            target=target,
            argument_digest=digest,
            preview_text=preview_text,
            expires_at=now + timedelta(seconds=self._ttl_seconds),
            risk_level=risk_level,
            scope_key=scope_key or tool_id,
            allowed_decisions=allowed_decisions,
        )
        with self._lock:
            self._pending[ticket.approval_id] = ticket
        return ticket

    def get_recorded_outcome(self, request_id: str) -> ActionResult | None:
        """Return any previously recorded outcome for deduplication."""
        with self._lock:
            return self._ledger.get(request_id)

    def record_outcome(self, result: ActionResult) -> None:
        """Record an action outcome in the deduplication ledger."""
        with self._lock:
            self._ledger[result.request_id] = result

    def consume_approval(
        self,
        approval_id: str,
        *,
        current_target: str,
        tool_id: str,
        arguments: dict[str, object],
        cancellation: CancellationToken,
    ) -> tuple[bool, str]:
        """Validate and consume a one-use approval ticket."""
        with self._lock:
            ticket = self._pending.pop(approval_id, None)

        if ticket is None:
            return False, "Approval ticket not found or already used"
        if cancellation.is_cancelled:
            return False, "Request was cancelled"
        if self._clock.now() > ticket.expires_at:
            return False, "Approval expired"
        if current_target != ticket.target:
            return False, "Target changed since preview; fresh approval required"
        expected_digest = compute_argument_digest(tool_id, current_target, arguments)
        if expected_digest != ticket.argument_digest:
            return False, "Arguments changed since preview; fresh approval required"
        return True, "Approved"

    def invalidate_all(self) -> int:
        """Invalidate all pending approvals (e.g. on Stop all)."""
        with self._lock:
            count = len(self._pending)
            self._pending.clear()
            return count

    def deny_ticket(self, approval_id: str, request_id: str, tool_id: str) -> ActionResult:
        """Consume and mark a ticket as denied."""
        with self._lock:
            self._pending.pop(approval_id, None)
            result = ActionResult(
                request_id=request_id,
                tool_id=tool_id,
                status=ActionStatus.DENIED,
                evidence="user_denied",
                summary=f"Denied {tool_id}",
            )
            self._ledger[request_id] = result
            return result
