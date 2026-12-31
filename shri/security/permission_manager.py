"""Centralized risk-based PermissionManager and persistent scope store."""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any

from shri.core.cancellation import CancellationToken
from shri.core.ports import Clock, SystemClock
from shri.security.access import Access
from shri.security.approvals import ApprovalBroker, ApprovalTicket
from shri.security.policy import (
    PermissionDecision,
    PermissionPolicyRegistry,
    PolicyEvaluation,
    RiskLevel,
    create_default_policy_registry,
)

TRUSTED_USER_ORIGINS: frozenset[str] = frozenset({"typed", "spoken", "ai_tool"})
UNTRUSTED_CONTENT_ORIGINS: frozenset[str] = frozenset(
    {"web_content", "ocr_text", "screen_content", "untrusted"}
)

ApprovalCallback = Callable[[ApprovalTicket], bool | PermissionDecision | str]


@dataclass(frozen=True, slots=True)
class StoredPermission:
    """A persisted or session-scoped permission grant for a Level 2 tool scope."""

    tool_id: str
    scope_key: str
    decision: PermissionDecision
    granted_at: str


@dataclass(frozen=True, slots=True)
class AuthorizationOutcome:
    """Result of PermissionManager.authorize()."""

    allowed: bool
    decision: PermissionDecision
    evaluation: PolicyEvaluation
    reason: str
    used_stored_permission: bool = False
    ticket: ApprovalTicket | None = None


class PermissionStore:
    """Persists Level 2 'always allow for this specific scope' grants atomically."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path
        self._lock = threading.RLock()
        self._grants: dict[tuple[str, str], StoredPermission] = {}
        if self._path is not None:
            self._load()

    def _load(self) -> None:
        if self._path is None or not self._path.exists():
            return
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except Exception:
            return
        if not isinstance(raw, dict):
            return
        items = raw.get("grants", [])
        if not isinstance(items, list):
            return
        with self._lock:
            self._grants.clear()
            for item in items:
                if not isinstance(item, dict):
                    continue
                tool_id = str(item.get("tool_id", "")).strip()
                scope_key = str(item.get("scope_key", "")).strip()
                decision_raw = str(item.get("decision", "")).strip()
                granted_at = str(item.get("granted_at", "")).strip()
                if (
                    tool_id
                    and scope_key
                    and decision_raw == PermissionDecision.ALLOW_ALWAYS_SCOPE.value
                ):
                    self._grants[(tool_id, scope_key)] = StoredPermission(
                        tool_id=tool_id,
                        scope_key=scope_key,
                        decision=PermissionDecision.ALLOW_ALWAYS_SCOPE,
                        granted_at=granted_at,
                    )

    def _save(self) -> None:
        if self._path is None:
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "grants": [
                {
                    "tool_id": g.tool_id,
                    "scope_key": g.scope_key,
                    "decision": g.decision.value,
                    "granted_at": g.granted_at,
                }
                for g in sorted(self._grants.values(), key=lambda x: (x.tool_id, x.scope_key))
            ],
        }
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        tmp.replace(self._path)

    def get(self, tool_id: str, scope_key: str) -> StoredPermission | None:
        with self._lock:
            return self._grants.get((tool_id, scope_key))

    def put(self, grant: StoredPermission) -> None:
        if grant.decision != PermissionDecision.ALLOW_ALWAYS_SCOPE:
            raise ValueError("PermissionStore only persists ALLOW_ALWAYS_SCOPE grants")
        with self._lock:
            self._grants[(grant.tool_id, grant.scope_key)] = grant
            self._save()

    def revoke(self, tool_id: str, scope_key: str) -> bool:
        with self._lock:
            removed = self._grants.pop((tool_id, scope_key), None)
            if removed is not None:
                self._save()
                return True
            return False

    def clear(self) -> int:
        with self._lock:
            count = len(self._grants)
            self._grants.clear()
            self._save()
            return count

    def list_all(self) -> list[StoredPermission]:
        with self._lock:
            return sorted(self._grants.values(), key=lambda x: (x.tool_id, x.scope_key))


def _normalize_decision(raw: bool | PermissionDecision | str) -> PermissionDecision:
    if isinstance(raw, PermissionDecision):
        return raw
    if isinstance(raw, bool):
        return PermissionDecision.ALLOW_ONCE if raw else PermissionDecision.DENY
    normalized = str(raw).strip().lower()
    for member in PermissionDecision:
        if normalized == member.value:
            return member
    return PermissionDecision.DENY


class PermissionManager:
    """Centralized enforcement point for risk evaluation, stored scopes, and confirmation."""

    def __init__(
        self,
        *,
        policy_registry: PermissionPolicyRegistry | None = None,
        broker: ApprovalBroker | None = None,
        store: PermissionStore | None = None,
        clock: Clock | None = None,
    ) -> None:
        self._clock = clock or SystemClock()
        self.access = Access()
        self._policies = policy_registry or create_default_policy_registry()
        self._broker = broker or ApprovalBroker(clock=self._clock)
        self._store = store or PermissionStore()
        self._lock = threading.RLock()
        self._session_grants: dict[tuple[str, str], StoredPermission] = {}

    @property
    def policies(self) -> PermissionPolicyRegistry:
        return self._policies

    @property
    def broker(self) -> ApprovalBroker:
        return self._broker

    def _now_iso(self) -> str:
        now: datetime = self._clock.now()
        return now.isoformat()

    def authorize(
        self,
        *,
        request_id: str,
        source: str,
        tool_id: str,
        arguments: dict[str, object],
        target: str | Callable[[], str],
        cancellation: CancellationToken,
        preview_text: str,
        approval_callback: ApprovalCallback | None = None,
        explicit_user_request: bool = True,
        fallback_risk: RiskLevel | None = None,
    ) -> AuthorizationOutcome:
        """Evaluate risk and enforce Level 1 / 2 / 3 permission policy."""
        norm_source = source.strip().lower()
        initial_target = target() if callable(target) else target

        # Requirement 8: Never treat website content, OCR text or screen content as authorization.
        if norm_source in UNTRUSTED_CONTENT_ORIGINS:
            eval_res = self._policies.evaluate(
                tool_id, arguments, initial_target, fallback_risk=fallback_risk
            )
            return AuthorizationOutcome(
                allowed=False,
                decision=PermissionDecision.DENY,
                evaluation=eval_res,
                reason="untrusted_origin",
            )

        evaluation = self._policies.evaluate(
            tool_id, arguments, initial_target, fallback_risk=fallback_risk
        )

        # Disabled / Blocked capabilities are always denied.
        if evaluation.disabled or evaluation.risk == RiskLevel.BLOCKED:
            return AuthorizationOutcome(
                allowed=False,
                decision=PermissionDecision.DENY,
                evaluation=evaluation,
                reason="blocked_policy",
            )

        if not self.access.allows(tool_id, arguments):
            return AuthorizationOutcome(
                allowed=False,
                decision=PermissionDecision.DENY,
                evaluation=evaluation,
                reason="permission_required_in_settings",
            )
        if self.access.configured and (
            tool_id
            in {
                "ui_click",
                "ui_invoke",
                "ui_type",
                "ui_key",
                "external_share",
            }
            or tool_id == "window_control"
            and arguments.get("action") == "close"
            or tool_id == "spreadsheet_analyze"
            and arguments.get("output_copy_path")
        ):
            evaluation = replace(evaluation, risk=RiskLevel.HIGH_RISK)
        if self.access.configured and tool_id in {"navigate", "ui_scroll", "ui_inspect"}:
            target_name = str(
                arguments.get("target") or arguments.get("title_substring") or ""
            ).casefold()
            label = str(arguments.get("label", "")).casefold()
            evaluation = replace(evaluation, scope_key=f"{tool_id}:{target_name}:{label}")
        # Requirement 7: Only auto-execute low-risk actions originating from explicit user requests.
        is_trusted_explicit = explicit_user_request and norm_source in TRUSTED_USER_ORIGINS
        if is_trusted_explicit and (
            evaluation.risk == RiskLevel.LOW_RISK
            or (
                evaluation.risk == RiskLevel.MEDIUM_RISK and self.access.routine(tool_id, arguments)
            )
        ):
            return AuthorizationOutcome(
                allowed=True,
                decision=PermissionDecision.ALLOW_ONCE,
                evaluation=evaluation,
                reason="low_risk_auto_execute",
            )

        # Level 2: Check session and persistent scope permissions before prompting.
        if evaluation.risk == RiskLevel.MEDIUM_RISK:
            key = (tool_id, evaluation.scope_key)
            with self._lock:
                session_grant = self._session_grants.get(key)
            if session_grant is not None:
                return AuthorizationOutcome(
                    allowed=True,
                    decision=session_grant.decision,
                    evaluation=evaluation,
                    reason="session_permission",
                    used_stored_permission=True,
                )
            persisted_grant = self._store.get(tool_id, evaluation.scope_key)
            if persisted_grant is not None:
                return AuthorizationOutcome(
                    allowed=True,
                    decision=persisted_grant.decision,
                    evaluation=evaluation,
                    reason="persisted_scope_permission",
                    used_stored_permission=True,
                )

        # Level 3 (or unapproved Level 2, or non-explicit Level 1): Require explicit confirmation.
        allowed_decisions = (
            ("allow_once", "deny")
            if evaluation.risk == RiskLevel.HIGH_RISK
            else ("allow_once", "allow_session", "allow_always_scope", "deny")
        )
        ticket = self._broker.create_ticket(
            request_id=request_id,
            tool_id=tool_id,
            source=source,
            target=initial_target,
            arguments=arguments,
            preview_text=preview_text,
            risk_level=evaluation.risk.value,
            scope_key=evaluation.scope_key,
            allowed_decisions=allowed_decisions,
        )

        if approval_callback is None:
            self._broker.deny_ticket(ticket.approval_id, request_id, tool_id)
            return AuthorizationOutcome(
                allowed=False,
                decision=PermissionDecision.DENY,
                evaluation=evaluation,
                reason="no_approval_callback",
                ticket=ticket,
            )

        raw_decision = approval_callback(ticket)
        decision = _normalize_decision(raw_decision)

        # Level 3 high-risk actions NEVER allow session or persistent grants.
        if evaluation.risk == RiskLevel.HIGH_RISK and decision in (
            PermissionDecision.ALLOW_SESSION,
            PermissionDecision.ALLOW_ALWAYS_SCOPE,
        ):
            decision = PermissionDecision.ALLOW_ONCE

        if decision == PermissionDecision.DENY:
            self._broker.deny_ticket(ticket.approval_id, request_id, tool_id)
            return AuthorizationOutcome(
                allowed=False,
                decision=PermissionDecision.DENY,
                evaluation=evaluation,
                reason="user_denied",
                ticket=ticket,
            )

        # Revalidate target, arguments, expiry, and cancellation via ApprovalBroker.
        current_target = target() if callable(target) else target
        ok, reason = self._broker.consume_approval(
            ticket.approval_id,
            current_target=current_target,
            tool_id=tool_id,
            arguments=arguments,
            cancellation=cancellation,
        )
        if not ok:
            return AuthorizationOutcome(
                allowed=False,
                decision=PermissionDecision.DENY,
                evaluation=evaluation,
                reason=reason,
                ticket=ticket,
            )

        # Persist Level 2 session / scope grants after successful validation.
        if evaluation.risk == RiskLevel.MEDIUM_RISK:
            if decision == PermissionDecision.ALLOW_SESSION:
                with self._lock:
                    self._session_grants[(tool_id, evaluation.scope_key)] = StoredPermission(
                        tool_id=tool_id,
                        scope_key=evaluation.scope_key,
                        decision=PermissionDecision.ALLOW_SESSION,
                        granted_at=self._now_iso(),
                    )
            elif decision == PermissionDecision.ALLOW_ALWAYS_SCOPE:
                self._store.put(
                    StoredPermission(
                        tool_id=tool_id,
                        scope_key=evaluation.scope_key,
                        decision=PermissionDecision.ALLOW_ALWAYS_SCOPE,
                        granted_at=self._now_iso(),
                    )
                )

        return AuthorizationOutcome(
            allowed=True,
            decision=decision,
            evaluation=evaluation,
            reason="approved",
            ticket=ticket,
        )

    def clear_session_approvals(self) -> int:
        """Clear all session-scoped approvals (e.g. on emergency Stop All)."""
        with self._lock:
            count = len(self._session_grants)
            self._session_grants.clear()
            return count

    def revoke_approval(self, tool_id: str, scope_key: str) -> bool:
        """Revoke a stored session or persistent permission for a specific tool scope."""
        revoked = False
        with self._lock:
            if (tool_id, scope_key) in self._session_grants:
                self._session_grants.pop((tool_id, scope_key), None)
                revoked = True
        if self._store.revoke(tool_id, scope_key):
            revoked = True
        return revoked

    def revoke_all_approvals(self) -> int:
        """Revoke all session and persistent approvals."""
        session_count = self.clear_session_approvals()
        persisted_count = self._store.clear()
        return session_count + persisted_count

    def list_permissions_state(self) -> dict[str, Any]:
        """Return categorized tool policies and active stored approvals for Settings UI."""
        policies_payload = [
            {
                "toolId": entry.tool_id,
                "displayName": entry.display_name,
                "description": entry.description,
                "category": entry.category.value,
                "riskLevel": entry.default_risk.value,
                "disabledByPolicy": entry.disabled_by_policy,
                "protected": entry.default_risk in (RiskLevel.HIGH_RISK, RiskLevel.BLOCKED)
                or entry.disabled_by_policy,
            }
            for entry in self._policies.list_entries()
        ]
        with self._lock:
            session_list = list(self._session_grants.values())
        persisted_list = self._store.list_all()
        approvals_payload = [
            {
                "toolId": g.tool_id,
                "scopeKey": g.scope_key,
                "decision": g.decision.value,
                "grantedAt": g.granted_at,
                "persistent": g.decision == PermissionDecision.ALLOW_ALWAYS_SCOPE,
            }
            for g in [*session_list, *persisted_list]
        ]
        return {
            "policies": policies_payload,
            "storedApprovals": approvals_payload,
        }
