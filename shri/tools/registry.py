"""Typed ToolSpec definition and central tool registry."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, ValidationError

from shri.core.errors import ErrorCode, ShriError
from shri.core.models import ActionStatus
from shri.security.policy import RiskLevel, is_category_blocked


class StrictToolArgs(BaseModel):
    """Base Pydantic model for all tool arguments: forbids unknown fields."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


@dataclass(frozen=True, slots=True)
class ToolSpec:
    """Validated specification for an executable SHRI tool."""

    name: str
    description: str
    args_model: type[StrictToolArgs]
    risk: RiskLevel
    category: str
    timeout_seconds: float
    preview: Callable[[StrictToolArgs], str]
    execute: Callable[[StrictToolArgs], tuple[ActionStatus, str, str]]
    verify: Callable[[StrictToolArgs], tuple[bool, str]] | None = None


class ToolRegistry:
    """Single registry for all validated SHRI tools."""

    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        if spec.name in self._tools:
            raise ValueError(f"Tool '{spec.name}' is already registered")
        if is_category_blocked(spec.category):
            raise ValueError(f"Tool '{spec.name}' uses blocked category '{spec.category}'")
        self._tools[spec.name] = spec

    def get(self, name: str) -> ToolSpec:
        spec = self._tools.get(name)
        if spec is None:
            raise ShriError(ErrorCode.NOT_FOUND, f"Unknown tool: {name}")
        return spec

    def list_names(self) -> tuple[str, ...]:
        return tuple(sorted(self._tools.keys()))

    def validate_args(self, name: str, raw_args: dict[str, object]) -> StrictToolArgs:
        """Validate untrusted tool arguments against the registered Pydantic schema."""
        spec = self.get(name)
        try:
            return spec.args_model.model_validate(raw_args)
        except ValidationError as exc:
            raise ShriError(
                ErrorCode.VALIDATION_FAILED,
                f"Invalid arguments for tool '{name}'",
                detail=str(exc),
            ) from exc
