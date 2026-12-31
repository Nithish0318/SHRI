"""Composition root for SHRI."""

from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

from shri.application.execute_tool import ToolExecutor
from shri.application.handle_request import RequestHandler
from shri.application.routing import IntelligenceRouter, RoutedReply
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
from shri.security.permission_manager import PermissionManager, PermissionStore
from shri.security.policy import create_default_policy_registry
from shri.services.lifecycle import AssistantController
from shri.services.usage import UsageTracker
from shri.tools.app_index import AppIndex
from shri.tools.browser import build_open_page_tool, playwright_fetch_readonly
from shri.tools.clipboard import build_read_clipboard_tool, default_win32_clipboard_reader
from shri.tools.desktop import DESKTOP_TOOL
from shri.tools.files import build_copy_file_tool, build_search_files_tool
from shri.tools.registry import ToolRegistry
from shri.tools.system_status import SYSTEM_STATUS_TOOL
from shri.tools.windows import (
    WINDOW_CONTROL_TOOL,
    _win32_window_control,
    build_launch_app_tool,
    build_media_control_tool,
    build_open_browser_url_tool,
    build_volume_control_tool,
    default_win32_launcher,
)
from shri.tools.youtube import YouTube
from shri.voice.worker import VoiceService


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
    permission_manager: PermissionManager
    app_index: AppIndex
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
    voice_service: VoiceService

    def shutdown(self) -> None:
        """Stop tasks, clear approvals, and release executors in reverse order."""
        self.controller.stop_all("shutdown")
        self.chatgpt_provider.stop()
        self.app_index.close()
        try:
            self.voice_service.shutdown()
        finally:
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
    app_index = AppIndex(resolved_dir)
    permission_store = PermissionStore(resolved_dir / "permissions.json")
    permission_manager = PermissionManager(
        policy_registry=create_default_policy_registry(app_index.trusted),
        broker=broker,
        store=permission_store,
        clock=active_clock,
    )

    tool_registry = ToolRegistry()
    tool_registry.register(SYSTEM_STATUS_TOOL)
    catalog = app_index if app_launcher is default_win32_launcher else None
    tool_registry.register(build_launch_app_tool(launcher=app_launcher, catalog=catalog))
    tool_registry.register(DESKTOP_TOOL)
    tool_registry.register(build_open_browser_url_tool())
    tool_registry.register(
        replace(WINDOW_CONTROL_TOOL, execute=lambda args: _win32_window_control(args, catalog))
    )
    youtube = YouTube()
    tool_registry.register(youtube.spec())
    tool_registry.register(build_volume_control_tool(youtube.volume))
    tool_registry.register(build_media_control_tool(youtube.media))
    tool_registry.register(build_read_clipboard_tool(reader=default_win32_clipboard_reader))
    tool_registry.register(
        build_search_files_tool(lambda: [Path(p) for p in settings_store.load().approved_folders])
    )
    tool_registry.register(
        build_copy_file_tool(lambda: [Path(p) for p in settings_store.load().approved_folders])
    )
    browser_profile = resolved_dir / "browser_profile"
    tool_registry.register(
        build_open_page_tool(fetcher=lambda url: playwright_fetch_readonly(url, browser_profile))
    )

    def init_desktop() -> None:
        if sys.platform == "win32":
            import pythoncom

            pythoncom.CoInitialize()

    def close_desktop() -> None:
        try:
            youtube.close()
        finally:
            if sys.platform == "win32":
                import pythoncom

                pythoncom.CoUninitialize()

    tool_executor = ToolExecutor(
        initialize=init_desktop,
        cleanup=close_desktop,
        registry=tool_registry,
        broker=broker,
        permission_manager=permission_manager,
    )
    notes = SqliteNoteRepository(database=database, clock=active_clock)
    reminders = SqliteReminderRepository(database=database, clock=active_clock)
    controller = AssistantController(
        event_bus=event_bus,
        broker=broker,
        permission_manager=permission_manager,
    )
    request_handler = RequestHandler(
        tool_executor=tool_executor,
        notes=notes,
        reminders=reminders,
        timezone_name=settings.timezone,
        app_lookup=catalog.lookup if catalog else None,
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

    def _route_spoken(req: object) -> RoutedReply:
        import asyncio

        from shri.core.models import UserRequest

        assert isinstance(req, UserRequest)
        current_settings = settings_store.load()
        routed = asyncio.run(
            router.route(
                req,
                selected_provider_id=current_settings.provider,
                paid_api_enabled=current_settings.paid_api_enabled,
            )
        )
        return routed

    voice_service = VoiceService(
        controller=controller,
        request_handler=request_handler,
        get_settings=lambda: settings,
        vault=vault,
        on_route_spoken=_route_spoken,
    )

    return AppContext(
        runtime_dir=resolved_dir,
        settings_store=settings_store,
        settings=settings,
        database=database,
        vault=vault,
        event_bus=event_bus,
        broker=broker,
        permission_manager=permission_manager,
        tool_registry=tool_registry,
        app_index=app_index,
        tool_executor=tool_executor,
        notes=notes,
        reminders=reminders,
        controller=controller,
        request_handler=request_handler,
        provider_registry=provider_registry,
        usage_tracker=usage_tracker,
        router=router,
        chatgpt_provider=chatgpt_provider,
        voice_service=voice_service,
    )
