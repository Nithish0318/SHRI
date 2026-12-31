"""Bounded multi-step task plan orchestration (max 12 steps, checkpoint resume, ref resolution)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import StrEnum

from shri.application.execute_tool import ApprovalCallback, ToolExecutor
from shri.core.cancellation import CancellationToken
from shri.core.errors import ErrorCode, ShriError
from shri.core.models import ActionResult, ActionStatus

_REF_RE = re.compile(r"^\$([A-Za-z0-9_-]+)\.([A-Za-z0-9_]+)$")


class StepStatus(StrEnum):
    PENDING = "pending"
    COMPLETED = "completed"
    PAUSED = "paused"
    CANCELLED = "cancelled"
    FAILED = "failed"
    UNKNOWN = "unknown"


@dataclass(slots=True)
class TaskStep:
    """Single typed step in a multi-step plan."""

    step_id: str
    tool_name: str
    raw_args: dict[str, object]
    depends_on: tuple[str, ...] = ()
    status: StepStatus = StepStatus.PENDING
    attempt: int = 1
    retry_safe: bool = False
    max_retries: int = 2
    result: ActionResult | None = None


@dataclass(slots=True)
class TaskPlan:
    """Ordered plan of at most 12 steps executed through the permission broker."""

    plan_id: str
    steps: list[TaskStep] = field(default_factory=list)
    MAX_STEPS = 12

    def __post_init__(self) -> None:
        if len(self.steps) > self.MAX_STEPS:
            raise ShriError(
                ErrorCode.VALIDATION_FAILED,
                f"TaskPlan exceeds maximum of {self.MAX_STEPS} steps.",
            )
        seen_ids: set[str] = set()
        for step in self.steps:
            if step.step_id in seen_ids:
                raise ShriError(
                    ErrorCode.VALIDATION_FAILED,
                    f"Duplicate step_id '{step.step_id}' in TaskPlan.",
                )
            seen_ids.add(step.step_id)


def _resolve_step_refs(
    raw_args: dict[str, object], completed_results: dict[str, ActionResult]
) -> dict[str, object]:
    """Resolve `$step_id.field` placeholders from validated earlier ActionResults only."""
    resolved: dict[str, object] = {}
    for k, v in raw_args.items():
        if isinstance(v, str):
            m = _REF_RE.fullmatch(v.strip())
            if m:
                ref_step_id, ref_field = m.group(1), m.group(2)
                prior = completed_results.get(ref_step_id)
                if prior is None:
                    raise ShriError(
                        ErrorCode.VALIDATION_FAILED,
                        f"Referenced step '{ref_step_id}' has not completed.",
                    )
                if ref_field in prior.data:
                    resolved[k] = prior.data[ref_field]
                elif hasattr(prior, ref_field):
                    resolved[k] = getattr(prior, ref_field)
                else:
                    raise ShriError(
                        ErrorCode.VALIDATION_FAILED,
                        f"Referenced field '{ref_field}' not found on step '{ref_step_id}'.",
                    )
                continue
        resolved[k] = v
    return resolved


class PlanExecutor:
    """Executes TaskPlan steps sequentially with checkpointing, ref resolution, and cancellation."""

    def __init__(self, tool_executor: ToolExecutor) -> None:
        self._executor = tool_executor

    def run_plan(
        self,
        plan: TaskPlan,
        *,
        source: str,
        cancellation: CancellationToken,
        approval_callback: ApprovalCallback | None = None,
    ) -> list[ActionResult]:
        results: list[ActionResult] = []
        completed_results: dict[str, ActionResult] = {
            s.step_id: s.result
            for s in plan.steps
            if s.status == StepStatus.COMPLETED and s.result is not None
        }
        completed_ids = {s.step_id for s in plan.steps if s.status == StepStatus.COMPLETED}

        for step in plan.steps:
            if step.status == StepStatus.COMPLETED:
                continue
            if step.status == StepStatus.UNKNOWN:
                # Never retry a timed-out write automatically.
                break
            if cancellation.is_cancelled:
                step.status = StepStatus.CANCELLED
                break
            if not all(dep in completed_ids for dep in step.depends_on):
                step.status = StepStatus.PAUSED
                break

            try:
                resolved_args = _resolve_step_refs(step.raw_args, completed_results)
            except ShriError as exc:
                err_res = ActionResult(
                    request_id=f"{plan.plan_id}:{step.step_id}:a{step.attempt}",
                    tool_id=step.tool_name,
                    status=ActionStatus.FAILED,
                    evidence="invalid_step_reference",
                    summary=str(exc),
                    error_code=str(exc.code),
                )
                step.result = err_res
                step.status = StepStatus.FAILED
                results.append(err_res)
                break

            end_attempt = step.attempt + (min(step.max_retries, 2) if step.retry_safe else 0)
            res: ActionResult | None = None
            while step.attempt <= end_attempt:
                res = self._executor.execute_request(
                    request_id=f"{plan.plan_id}:{step.step_id}:a{step.attempt}",
                    source=source,
                    tool_name=step.tool_name,
                    raw_args=resolved_args,
                    cancellation=cancellation,
                    approval_callback=approval_callback,
                )
                if res.status in (ActionStatus.VERIFIED, ActionStatus.SUBMITTED):
                    break
                if res.status in (
                    ActionStatus.UNKNOWN,
                    ActionStatus.CANCELLED,
                    ActionStatus.DENIED,
                ):
                    break
                if step.retry_safe and res.retry_safe and step.attempt < end_attempt:
                    step.attempt += 1
                    continue
                break

            assert res is not None
            step.result = res
            results.append(res)

            if res.status in (ActionStatus.VERIFIED, ActionStatus.SUBMITTED):
                step.status = StepStatus.COMPLETED
                completed_ids.add(step.step_id)
                completed_results[step.step_id] = res
            elif res.status == ActionStatus.UNKNOWN:
                step.status = StepStatus.UNKNOWN
                break
            elif res.status == ActionStatus.CANCELLED:
                step.status = StepStatus.CANCELLED
                break
            else:
                step.status = StepStatus.FAILED
                break

        return results
