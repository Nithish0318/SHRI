"""Composition root for SHRI."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from shri.application.execute_tool import ToolExecutor
from shri.application.handle_request import RequestHandler
from shri.config.settings import Settings, SettingsStore, get_runtime_data_dir
from shri.core.events import EventBus
from shri.core.ports import Clock, SystemClock
from shri.memory.database import Database
from shri.memory.repositories.local_store import (
    SqliteNoteRepository,
    SqliteReminderRepository,
)
from shri.security.approvals import ApprovalBroker
from shri.security.credentials import CredentialVault
from shri.services.lifecycle import AssistantController
from shri.tools.registry import ToolRegistry
from shri.tools.system_status import SYSTEM_STATUS_TOOL
from shri.tools.windows import build_launch_app_tool, default_win32_launcher


@dataclass(slots=True)
class AppContext:
    """Holds initialized runtime services and shuts them down in reverse order."""

    runtime_dir: Path
    settings_store: SettingsStore
    settings: Settings
    database: Database
    vault: CredentialVault
    event_bus: EventBus
    broker: ApprovalBroker
    tool_registry: ToolRegistry
    tool_executor: ToolExecutor
    notes: SqliteNoteRepository
    reminders: SqliteReminderRepository
    controller: AssistantController
    request_handler: RequestHandler

    def shutdown(self) -> None:
        """Stop tasks, clear approvals, and release executors in reverse order."""
        self.controller.stop_all("shutdown")
        self.tool_executor.shutdown()


def create_app_context(
    runtime_dir: Path | None = None,
    *,
    clock: Clock | None = None,
    app_launcher: Callable[[str], tuple[bool, str]] = default_win32_launcher,
) -> AppContext:
    """Initialize local state, wire dependencies, and return AppContext."""
    resolved_dir = runtime_dir or get_runtime_data_dir()
    resolved_dir.mkdir(parents=True, exist_ok=True)
    active_clock = clock or SystemClock()

    settings_store = SettingsStore(resolved_dir / "settings.json")
    settings = settings_store.load()

    database = Database(resolved_dir / "shri.db")
    database.migrate()

    vault = CredentialVault()
    event_bus = EventBus()
    broker = ApprovalBroker(clock=active_clock)

    tool_registry = ToolRegistry()
    tool_registry.register(SYSTEM_STATUS_TOOL)
    tool_registry.register(build_launch_app_tool(launcher=app_launcher))

    tool_executor = ToolExecutor(registry=tool_registry, broker=broker)
    notes = SqliteNoteRepository(database=database, clock=active_clock)
    reminders = SqliteReminderRepository(database=database, clock=active_clock)
    controller = AssistantController(event_bus=event_bus, broker=broker)
    request_handler = RequestHandler(
        tool_executor=tool_executor,
        notes=notes,
        reminders=reminders,
        timezone_name=settings.timezone,
        clock=active_clock,
    )

    return AppContext(
        runtime_dir=resolved_dir,
        settings_store=settings_store,
        settings=settings,
        database=database,
        vault=vault,
        event_bus=event_bus,
        broker=broker,
        tool_registry=tool_registry,
        tool_executor=tool_executor,
        notes=notes,
        reminders=reminders,
        controller=controller,
        request_handler=request_handler,
    )
