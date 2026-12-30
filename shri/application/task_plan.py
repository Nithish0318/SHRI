"""Bounded multi-step task plan orchestration (max 8 steps, checkpoint resume)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from shri.application.execute_tool import ApprovalCallback, ToolExecutor
from shri.core.cancellation import CancellationToken
from shri.core.errors import ErrorCode, ShriError
from shri.core.models import ActionResult, ActionStatus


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
    result: ActionResult | None = None


@dataclass(slots=True)
class TaskPlan:
    """Ordered plan of at most 8 steps executed through the permission broker."""

    plan_id: str
    steps: list[TaskStep] = field(default_factory=list)
    MAX_STEPS = 8

    def __post_init__(self) -> None:
        if len(self.steps) > self.MAX_STEPS:
            raise ShriError(
                ErrorCode.VALIDATION_FAILED,
                f"TaskPlan exceeds maximum of {self.MAX_STEPS} steps.",
            )


class PlanExecutor:
    """Executes TaskPlan steps sequentially with checkpointing and cancellation."""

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

            res = self._executor.execute_request(
                request_id=f"{plan.plan_id}:{step.step_id}:a{step.attempt}",
                source=source,
                tool_name=step.tool_name,
                raw_args=step.raw_args,
                cancellation=cancellation,
                approval_callback=approval_callback,
            )
            step.result = res
            results.append(res)

            if res.status in (ActionStatus.VERIFIED, ActionStatus.SUBMITTED):
                step.status = StepStatus.COMPLETED
                completed_ids.add(step.step_id)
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
