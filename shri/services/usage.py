"""Estimated usage tracking and local budget guardrails (no content stored)."""

from __future__ import annotations

import threading
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class UsageRecord:
    """Content-free usage metadata for a single provider call."""

    provider_id: str
    model_id: str
    duration_ms: float
    estimated_cost_usd: float | None
    error_code: str | None = None


@dataclass(frozen=True, slots=True)
class BudgetStatus:
    """Current budget evaluation."""

    total_estimated_usd: float
    limit_usd: float
    ratio: float
    warning_reached: bool
    blocked: bool
    display_total: str


class UsageTracker:
    """Tracks estimated usage, outbound model call counts, and enforces 80% warn / 100% block."""

    def __init__(self, monthly_budget_usd: float = 5.0) -> None:
        self._limit_usd = max(0.0, monthly_budget_usd)
        self._lock = threading.Lock()
        self._records: list[UsageRecord] = []
        self._outbound_calls: int = 0

    def record_outbound_call(self) -> int:
        """Increment and return total outbound model transport calls."""
        with self._lock:
            self._outbound_calls += 1
            return self._outbound_calls

    @property
    def outbound_call_count(self) -> int:
        with self._lock:
            return self._outbound_calls

    def record(self, entry: UsageRecord) -> None:
        with self._lock:
            self._records.append(entry)

    def status(self) -> BudgetStatus:
        with self._lock:
            known_costs = [
                r.estimated_cost_usd for r in self._records if r.estimated_cost_usd is not None
            ]
            has_unknown = any(r.estimated_cost_usd is None for r in self._records)
        total = sum(known_costs)
        ratio = (total / self._limit_usd) if self._limit_usd > 0 else 1.0
        display = f"${total:.4f}" if not has_unknown else f"${total:.4f} (+ unknown)"
        return BudgetStatus(
            total_estimated_usd=total,
            limit_usd=self._limit_usd,
            ratio=ratio,
            warning_reached=ratio >= 0.80,
            blocked=ratio >= 1.00,
            display_total=display,
        )

    def can_use_paid_provider(self) -> tuple[bool, str]:
        st = self.status()
        if st.blocked:
            return (
                False,
                f"Monthly estimated budget reached ({st.display_total} / ${st.limit_usd:.2f})",
            )
        if st.warning_reached:
            return True, f"Budget warning: {st.ratio * 100:.0f}% used"
        return True, "ok"
