"""Allowlisted Windows application launch and control tools."""

from __future__ import annotations

import subprocess
from collections.abc import Callable
from typing import Literal

from pydantic import Field

from shri.core.models import ActionStatus
from shri.security.policy import RiskLevel
from shri.tools.registry import StrictToolArgs, ToolSpec

ALLOWED_APPS: dict[str, str] = {
    "calculator": "calc.exe",
    "notepad": "notepad.exe",
    "explorer": "explorer.exe",
}


class LaunchAppArgs(StrictToolArgs):
    """Arguments for launching an allowlisted Windows application."""

    app_id: Literal["calculator", "notepad", "explorer"] = Field(
        description="Allowlisted application identifier"
    )


def default_win32_launcher(executable: str) -> tuple[bool, str]:
    """Launch an allowlisted Windows executable without shell interpolation."""
    proc = subprocess.Popen([executable], shell=False)
    return True, f"pid={proc.pid}"


def build_launch_app_tool(
    launcher: Callable[[str], tuple[bool, str]] = default_win32_launcher,
) -> ToolSpec:
    """Create the launch_app ToolSpec with an injectable launcher for testing."""

    def _preview(args: StrictToolArgs) -> str:
        assert isinstance(args, LaunchAppArgs)
        return f"Open {args.app_id.title()} ({ALLOWED_APPS[args.app_id]})"

    def _execute(args: StrictToolArgs) -> tuple[ActionStatus, str, str]:
        assert isinstance(args, LaunchAppArgs)
        executable = ALLOWED_APPS[args.app_id]
        ok, evidence = launcher(executable)
        if not ok:
            return ActionStatus.FAILED, evidence, f"Could not open {args.app_id.title()}."
        return (
            ActionStatus.VERIFIED,
            evidence,
            f"Opened {args.app_id.title()} ({evidence}).",
        )

    return ToolSpec(
        name="launch_app",
        description="Launch an allowlisted local Windows application.",
        args_model=LaunchAppArgs,
        risk=RiskLevel.APPROVAL_REQUIRED,
        category="app_launch",
        timeout_seconds=10.0,
        preview=_preview,
        execute=_execute,
    )
