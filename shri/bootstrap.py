"""Composition root for SHRI."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from shri.application.execute_tool import ToolExecutor
from shri.application.handle_request import RequestHandler
from shri.application.routing import IntelligenceRouter
from shri.config.settings import Settings, SettingsStore, get_runtime_data_dir
from shri.core.events import EventBus
from shri.core.ports import Clock, SystemClock
from shri.memory.database import Database
from shri.memory.repositories.local_store import (
    SqliteNoteRepository,
    SqliteReminderRepository,
)
from shri.providers.chatgpt_plan import ChatGptPlanProvider
from shri.providers.gemini import GeminiApiProvider
from shri.providers.local import LocalCommandsProvider, OllamaLocalProvider
from shri.providers.openai_api import OpenAiApiProvider
from shri.providers.registry import ProviderRegistry
from shri.security.approvals import ApprovalBroker
from shri.security.credentials import CredentialVault
from shri.services.lifecycle import AssistantController
from shri.services.usage import UsageTracker
from shri.tools.browser import build_open_page_tool, playwright_fetch_readonly
from shri.tools.registry import ToolRegistry
from shri.tools.system_status import SYSTEM_STATUS_TOOL
from shri.tools.windows import (
    WINDOW_CONTROL_TOOL,
    build_launch_app_tool,
    build_open_browser_url_tool,
    default_win32_launcher,
)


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
    provider_registry: ProviderRegistry
    usage_tracker: UsageTracker
    router: IntelligenceRouter
    chatgpt_provider: ChatGptPlanProvider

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
    tool_registry.register(build_open_browser_url_tool())
    tool_registry.register(WINDOW_CONTROL_TOOL)
    browser_profile = resolved_dir / "browser_profile"
    tool_registry.register(
        build_open_page_tool(fetcher=lambda url: playwright_fetch_readonly(url, browser_profile))
    )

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

    provider_registry = ProviderRegistry()
    provider_registry.register(LocalCommandsProvider())
    provider_registry.register(OllamaLocalProvider())
    provider_registry.register(
        GeminiApiProvider(vault=vault, paid_api_enabled=settings.paid_api_enabled)
    )
    provider_registry.register(
        OpenAiApiProvider(vault=vault, paid_api_enabled=settings.paid_api_enabled)
    )
    chatgpt_provider = ChatGptPlanProvider(vault=vault, client_eligible=True)
    provider_registry.register(chatgpt_provider)

    usage_tracker = UsageTracker()
    router = IntelligenceRouter(
        local_handler=request_handler,
        providers=provider_registry,
        usage_tracker=usage_tracker,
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
        provider_registry=provider_registry,
        usage_tracker=usage_tracker,
        router=router,
        chatgpt_provider=chatgpt_provider,
    )
