"""SQLite workflow template store and revalidating replayer (no stored approvals/secrets)."""

from __future__ import annotations

import json
import re
import sqlite3
import uuid
from dataclasses import dataclass, field

from shri.application.execute_tool import ApprovalCallback, ToolExecutor
from shri.application.task_plan import PlanExecutor, TaskPlan, TaskStep
from shri.core.cancellation import CancellationToken
from shri.core.errors import ErrorCode, ShriError
from shri.core.models import ActionResult
from shri.core.ports import Clock, SystemClock
from shri.memory.database import Database
from shri.tools.registry import ToolRegistry

_FORBIDDEN_FIELDS = frozenset(
    {"approval", "approval_id", "password", "secret", "token", "otp", "pin"}
)
_PARAM_RE = re.compile(r"\{([A-Za-z0-9_]+)\}")


@dataclass(frozen=True, slots=True)
class WorkflowStepTemplate:
    """Single step in a reusable workflow template."""

    step_id: str
    tool_name: str
    args_template: dict[str, object]
    expected_outcome: str = ""
    recovery_rule: str = "stop"
    depends_on: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class WorkflowTemplate:
    """Reusable parameterized workflow persisted in SQLite."""

    id: str
    name: str
    app_identity: str
    compatible_version: str
    parameters: tuple[str, ...]
    steps: tuple[WorkflowStepTemplate, ...]
    enabled: bool = True
    invalidated_reason: str = ""
    created_at: str = ""
    updated_at: str = ""


def _sanitize_args_template(args: dict[str, object]) -> dict[str, object]:
    for key in args:
        value = args[key]
        if (
            not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", key)
            or any(
                part in _FORBIDDEN_FIELDS | {"key", "credential", "cookie", "authorization"}
                for part in key.split("_")
            )
            or not isinstance(value, str)
            or not _PARAM_RE.fullmatch(value)
        ):
            raise ShriError(
                ErrorCode.VALIDATION_FAILED,
                f"Workflow templates cannot store sensitive field '{key}'.",
            )
    return dict(args)


class WorkflowStore:
    """CRUD and invalidation management for saved workflows in SQLite."""

    def __init__(self, database: Database, clock: Clock | None = None) -> None:
        self._db = database
        self._clock = clock or SystemClock()

    def save(
        self,
        *,
        name: str,
        steps: list[WorkflowStepTemplate],
        parameters: list[str] | None = None,
        app_identity: str = "",
        compatible_version: str = "",
    ) -> WorkflowTemplate:
        if not name.strip():
            raise ShriError(ErrorCode.VALIDATION_FAILED, "Workflow name is required.")
        if not steps or len(steps) > TaskPlan.MAX_STEPS:
            raise ShriError(
                ErrorCode.VALIDATION_FAILED,
                f"Workflow must have 1..{TaskPlan.MAX_STEPS} steps.",
            )
        for step in steps:
            for value in step.args_template.values():
                if not isinstance(value, str) or value[1:-1] not in (parameters or []):
                    raise ShriError(
                        ErrorCode.VALIDATION_FAILED, "Use declared workflow references."
                    )
            for token in [step.step_id, step.tool_name, *step.depends_on, *(parameters or [])]:
                if not re.fullmatch("[A-Za-z0-9_-]{1,64}", token):
                    raise ShriError(ErrorCode.VALIDATION_FAILED, "Invalid workflow identifier.")
            if step.expected_outcome and step.expected_outcome not in {
                "verified",
                "opened",
                "success",
            }:
                raise ShriError(ErrorCode.VALIDATION_FAILED, "Choose a structured outcome.")
            if step.recovery_rule not in {"stop", "ask", "skip"}:
                raise ShriError(ErrorCode.VALIDATION_FAILED, "Choose a recovery rule.")
        sanitized_steps = [
            {
                "step_id": s.step_id,
                "tool_name": s.tool_name,
                "args_template": _sanitize_args_template(s.args_template),
                "expected_outcome": s.expected_outcome,
                "recovery_rule": s.recovery_rule,
                "depends_on": list(s.depends_on),
            }
            for s in steps
        ]
        now = self._clock.now().isoformat()
        wf_id = "wf_" + uuid.uuid4().hex[:12]
        params = list(parameters or ())
        with self._db.write_transaction() as conn:
            conn.execute(
                """
                INSERT INTO workflows (
                    id, name, app_identity, compatible_version,
                    parameters_json, steps_json, enabled, invalidated_reason,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, 1, '', ?, ?)
                """,
                (
                    wf_id,
                    name.strip(),
                    app_identity,
                    compatible_version,
                    json.dumps(params),
                    json.dumps(sanitized_steps),
                    now,
                    now,
                ),
            )
        return self.get_by_id(wf_id)  # type: ignore[return-value]

    def _row_to_template(self, row: sqlite3.Row) -> WorkflowTemplate:
        r = row
        raw_steps = json.loads(r["steps_json"])
        steps = tuple(
            WorkflowStepTemplate(
                step_id=str(s["step_id"]),
                tool_name=str(s["tool_name"]),
                args_template=dict(s["args_template"]),
                expected_outcome=str(s.get("expected_outcome", "")),
                recovery_rule=str(s.get("recovery_rule", "stop")),
                depends_on=tuple(s.get("depends_on", ())),
            )
            for s in raw_steps
        )
        return WorkflowTemplate(
            id=str(r["id"]),
            name=str(r["name"]),
            app_identity=str(r["app_identity"]),
            compatible_version=str(r["compatible_version"]),
            parameters=tuple(json.loads(r["parameters_json"])),
            steps=steps,
            enabled=bool(r["enabled"]),
            invalidated_reason=str(r["invalidated_reason"]),
            created_at=str(r["created_at"]),
            updated_at=str(r["updated_at"]),
        )

    def get_by_id(self, workflow_id: str) -> WorkflowTemplate | None:
        with self._db.read_connection() as conn:
            row = conn.execute("SELECT * FROM workflows WHERE id = ?", (workflow_id,)).fetchone()
            return self._row_to_template(row) if row else None

    def get_by_name(self, name: str) -> WorkflowTemplate | None:
        with self._db.read_connection() as conn:
            row = conn.execute("SELECT * FROM workflows WHERE name = ?", (name.strip(),)).fetchone()
            return self._row_to_template(row) if row else None

    def list_all(self) -> list[WorkflowTemplate]:
        with self._db.read_connection() as conn:
            rows = conn.execute("SELECT * FROM workflows ORDER BY created_at DESC").fetchall()
            return [self._row_to_template(r) for r in rows]

    def rename(self, workflow_id: str, new_name: str) -> None:
        now = self._clock.now().isoformat()
        with self._db.write_transaction() as conn:
            conn.execute(
                "UPDATE workflows SET name = ?, updated_at = ? WHERE id = ?",
                (new_name.strip(), now, workflow_id),
            )

    def set_enabled(self, workflow_id: str, enabled: bool) -> None:
        now = self._clock.now().isoformat()
        with self._db.write_transaction() as conn:
            conn.execute(
                "UPDATE workflows SET enabled = ?, updated_at = ? WHERE id = ?",
                (1 if enabled else 0, now, workflow_id),
            )

    def invalidate(self, workflow_id: str, reason: str) -> None:
        now = self._clock.now().isoformat()
        with self._db.write_transaction() as conn:
            conn.execute(
                "UPDATE workflows SET enabled = 0, invalidated_reason = ?, updated_at = ? "
                "WHERE id = ?",
                (reason, now, workflow_id),
            )

    def delete(self, workflow_id: str) -> None:
        with self._db.write_transaction() as conn:
            conn.execute("DELETE FROM workflows WHERE id = ?", (workflow_id,))


@dataclass(slots=True)
class WorkflowReplayer:
    """Validates workflow compatibility, substitutes parameters, and runs via PlanExecutor."""

    registry: ToolRegistry
    tool_executor: ToolExecutor
    store: WorkflowStore
    plan_executor: PlanExecutor = field(init=False)

    def __post_init__(self) -> None:
        self.plan_executor = PlanExecutor(self.tool_executor)

    def preview(self, template: WorkflowTemplate, params: dict[str, str]) -> list[str]:
        lines: list[str] = []
        for s in template.steps:
            bound = self._bind_args(s.args_template, params)
            lines.append(f"{s.step_id}: {s.tool_name}({bound})")
        return lines

    @staticmethod
    def _bind_args(args_template: dict[str, object], params: dict[str, str]) -> dict[str, object]:
        bound: dict[str, object] = {}
        for k, v in args_template.items():
            if isinstance(v, str):

                def _sub(match: re.Match[str]) -> str:
                    pname = match.group(1)
                    if pname not in params:
                        raise ShriError(
                            ErrorCode.VALIDATION_FAILED,
                            f"Missing required workflow parameter '{pname}'.",
                        )
                    return params[pname]

                bound[k] = _PARAM_RE.sub(_sub, v)
            else:
                bound[k] = v
        return bound

    def replay(
        self,
        workflow_id: str,
        *,
        params: dict[str, str] | None = None,
        current_version: str | None = None,
        cancellation: CancellationToken | None = None,
        approval_callback: ApprovalCallback | None = None,
    ) -> list[ActionResult]:
        tpl = self.store.get_by_id(workflow_id)
        if tpl is None:
            raise ShriError(ErrorCode.NOT_FOUND, f"Workflow '{workflow_id}' not found.")
        if not tpl.enabled:
            reason = tpl.invalidated_reason or "Workflow is disabled."
            raise ShriError(ErrorCode.PERMISSION_DENIED, reason)
        if (
            tpl.compatible_version
            and current_version is not None
            and current_version != tpl.compatible_version
        ):
            self.store.invalidate(
                tpl.id,
                f"Incompatible version: expected {tpl.compatible_version}, got {current_version}.",
            )
            raise ShriError(
                ErrorCode.VALIDATION_FAILED,
                f"Workflow invalidated due to UI/version change ({current_version}).",
            )

        bound_params = params or {}
        plan_steps: list[TaskStep] = []
        for s in tpl.steps:
            # Revalidate every tool and its arguments against the live registry before execution
            bound_args = self._bind_args(s.args_template, bound_params)
            self.registry.validate_args(s.tool_name, bound_args)
            plan_steps.append(
                TaskStep(
                    step_id=s.step_id,
                    tool_name=s.tool_name,
                    raw_args=bound_args,
                    depends_on=s.depends_on,
                )
            )

        plan = TaskPlan(plan_id=f"replay_{tpl.id}_{uuid.uuid4().hex[:8]}", steps=plan_steps)
        return self.plan_executor.run_plan(
            plan,
            source="workflow_replay",
            cancellation=cancellation or CancellationToken(),
            approval_callback=approval_callback,
        )
