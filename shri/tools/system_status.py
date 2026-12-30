"""Read-only system status tool (CPU, RAM, battery)."""

from __future__ import annotations

import psutil

from shri.core.models import ActionStatus
from shri.security.policy import RiskLevel
from shri.tools.registry import StrictToolArgs, ToolSpec


class SystemStatusArgs(StrictToolArgs):
    """Arguments for system_status (none required)."""


def _preview_system_status(_args: StrictToolArgs) -> str:
    return "Read local CPU, memory, and battery status."


def _execute_system_status(_args: StrictToolArgs) -> tuple[ActionStatus, str, str]:
    cpu_pct = psutil.cpu_percent(interval=0.0)
    mem = psutil.virtual_memory()
    battery = psutil.sensors_battery()
    bat_str = (
        f"{battery.percent:.0f}% ({'charging' if battery.power_plugged else 'battery'})"
        if battery
        else "no battery"
    )
    summary = f"CPU: {cpu_pct:.0f}%, RAM: {mem.percent:.0f}%, Power: {bat_str}"
    return ActionStatus.VERIFIED, "psutil_read", summary


SYSTEM_STATUS_TOOL = ToolSpec(
    name="system_status",
    description="Check local CPU, memory, and battery status.",
    args_model=SystemStatusArgs,
    risk=RiskLevel.SAFE_READ,
    category="system_read",
    timeout_seconds=5.0,
    preview=_preview_system_status,
    execute=_execute_system_status,
)
