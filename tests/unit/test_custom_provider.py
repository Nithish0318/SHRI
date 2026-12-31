"""Unit tests for the Custom OpenAI-compatible model provider and settings."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from shri.config.settings import Settings, SettingsStore
from shri.core.cancellation import CancellationToken
from shri.core.events import EventBus
from shri.core.models import (
    ProviderCompletedEvent,
    ProviderRequest,
    TextDeltaEvent,
)
from shri.memory.database import Database
from shri.memory.repositories.local_store import SqliteNoteRepository, SqliteReminderRepository
from shri.providers.custom import (
    CustomOpenAiProvider,
    is_loopback_url,
    normalize_chat_completions_url,
)
from shri.security.approvals import ApprovalBroker
from shri.security.credentials import CredentialVault
from shri.services.lifecycle import AssistantController
from shri.services.usage import UsageTracker
from shri.ui.studio.presenter import StudioPresenter


class _InMemoryVault(CredentialVault):
    def __init__(self) -> None:
        self._data: dict[str, str] = {}

    def set_secret(self, key: str, value: str) -> None:
        self._data[key] = value

    def get_secret(self, key: str) -> str | None:
        return self._data.get(key)


def test_url_normalization_and_loopback_detection() -> None:
    assert (
        normalize_chat_completions_url("https://api.groq.com/openai/v1")
        == "https://api.groq.com/openai/v1/chat/completions"
    )
    assert (
        normalize_chat_completions_url("http://localhost:1234/v1/chat/completions/")
        == "http://localhost:1234/v1/chat/completions"
    )
    assert is_loopback_url("http://localhost:1234/v1") is True
    assert is_loopback_url("http://127.0.0.1:8000/v1") is True
    assert is_loopback_url("https://api.groq.com/openai/v1") is False


def test_settings_custom_url_validation() -> None:
    # Remote http:// rejected; https:// allowed; localhost http:// allowed
    with pytest.raises(ValueError):
        Settings(
            owner="Nithish",
            assistant="Shri",
            custom_model_url="http://api.example.com/v1",
        )

    local_cfg = Settings(
        owner="Nithish",
        assistant="Shri",
        provider="custom",
        custom_model_url="http://localhost:1234/v1",
        custom_model_name="qwen2.5",
        paid_api_enabled=False,
    )
    assert local_cfg.provider == "custom"

    remote_cfg = Settings(
        owner="Nithish",
        assistant="Shri",
        provider="custom",
        custom_model_url="https://api.groq.com/openai/v1",
        custom_model_name="llama-3.3-70b-versatile",
        paid_api_enabled=False,
    )
    assert remote_cfg.provider == "custom"


async def test_custom_provider_sse_streaming_and_optional_key() -> None:
    vault = _InMemoryVault()
    seen: list[tuple[str, dict[str, str], dict[str, object]]] = []

    def fake_transport(
        url: str, headers: dict[str, str], payload: dict[str, object], _timeout: float
    ) -> tuple[str, list[str]]:
        seen.append((url, headers, payload))
        lines = [
            'data: {"choices":[{"delta":{"content":"Vanakkam "}}]}',
            'data: {"choices":[{"delta":{"content":"Nithish!"}}]}',
            "data: [DONE]",
        ]
        return "text/event-stream", lines

    prov = CustomOpenAiProvider(
        vault=vault,
        base_url="http://localhost:1234/v1",
        model_name="local-qwen",
        paid_api_enabled=False,
        transport=fake_transport,
    )
    assert prov.capabilities.offline is True
    assert prov.capabilities.billing_type == "free_local"

    events = [
        ev
        async for ev in prov.stream_reply(
            ProviderRequest(
                request_id="r1",
                capability="text",
                context_text="Hello",
                cancellation=CancellationToken(),
            )
        )
    ]
    assert [e.delta for e in events if isinstance(e, TextDeltaEvent)] == [
        "Vanakkam ",
        "Nithish!",
    ]
    completed = [e for e in events if isinstance(e, ProviderCompletedEvent)]
    assert len(completed) == 1
    assert completed[0].full_text == "Vanakkam Nithish!"
    assert seen[0][0] == "http://localhost:1234/v1/chat/completions"
    assert "Authorization" not in seen[0][1]


async def test_custom_provider_json_fallback_and_remote_paid_gate() -> None:
    vault = _InMemoryVault()
    vault.set_secret(
        CustomOpenAiProvider.key_name("https://api.groq.com/openai/v1/chat/completions"),
        "sk-custom-test",
    )
    seen_headers: list[dict[str, str]] = []

    def fake_json_transport(
        _url: str, headers: dict[str, str], _payload: dict[str, object], _timeout: float
    ) -> tuple[str, list[str]]:
        seen_headers.append(headers)
        body = json.dumps({"choices": [{"message": {"content": "JSON reply"}}]})
        return "application/json", [body]

    prov = CustomOpenAiProvider(
        vault=vault,
        base_url="https://api.groq.com/openai/v1",
        model_name="llama-3.3-70b-versatile",
        paid_api_enabled=False,
        transport=fake_json_transport,
    )
    assert prov.capabilities.billing_type == "custom_endpoint"

    ok_events = [
        ev
        async for ev in prov.stream_reply(
            ProviderRequest(request_id="r2", capability="text", context_text="Hi")
        )
    ]
    assert isinstance(ok_events[-1], ProviderCompletedEvent)
    assert ok_events[-1].full_text == "JSON reply"
    assert seen_headers[0]["Authorization"] == "Bearer sk-custom-test"


def test_presenter_custom_model_configuration(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path / "settings.json")
    settings = store.load()
    db = Database(tmp_path / "shri.db")
    db.migrate()
    broker = ApprovalBroker()
    controller = AssistantController(EventBus(), broker)

    configured: list[tuple[str, str]] = []
    saved_keys: list[tuple[str, str]] = []

    from shri.application.execute_tool import ToolExecutor
    from shri.application.handle_request import RequestHandler
    from shri.tools.registry import ToolRegistry

    exe = ToolExecutor(ToolRegistry(), broker)
    handler = RequestHandler(
        tool_executor=exe,
        notes=SqliteNoteRepository(db),
        reminders=SqliteReminderRepository(db),
    )

    presenter = StudioPresenter(
        controller=controller,
        request_handler=handler,
        settings_store=store,
        get_settings=lambda: settings,
        update_settings=lambda s: None,
        notes=SqliteNoteRepository(db),
        reminders=SqliteReminderRepository(db),
        usage_tracker=UsageTracker(),
        provider_capabilities=[],
        provider_models={},
        selected_models={},
        on_save_api_key=lambda k, v: saved_keys.append((k, v)) or "Saved",
        on_custom_model_changed=lambda u, m: configured.append((u, m)),
    )

    res = presenter.update_general_settings(
        {"customModelUrl": "http://localhost:1234/v1", "customModelName": "my-model"}
    )
    assert res["customModelUrl"] == "http://localhost:1234/v1"
    assert res["customModelName"] == "my-model"
    assert configured == [("http://localhost:1234/v1", "my-model")]

    msg = presenter.save_api_key("custom_api_key", "secret-123")
    assert msg == "Saved"
    assert saved_keys == [("custom_api_key", "secret-123")]
    exe.shutdown()


async def test_custom_provider_tool_calling_and_router_execution(tmp_path: Path) -> None:
    from shri.application.execute_tool import ToolExecutor
    from shri.application.handle_request import RequestHandler
    from shri.application.routing import IntelligenceRouter
    from shri.core.models import ActionStatus, RequestOrigin, UserRequest
    from shri.providers.registry import ProviderRegistry
    from shri.tools.desktop import build_ui_invoke_tool
    from shri.tools.registry import ToolRegistry

    vault = _InMemoryVault()
    seen_payloads: list[dict[str, object]] = []
    invoked: list[tuple[str, str]] = []

    def fake_sse_tool_transport(
        _url: str, _headers: dict[str, str], payload: dict[str, object], _timeout: float
    ) -> tuple[str, list[str]]:
        seen_payloads.append(payload)
        if len(seen_payloads) > 1:
            return "text/event-stream", [
                'data: {"choices":[{"delta":{"content":"Invoked \'Continue Education Mode\'."}}]}',
                "data: [DONE]",
            ]
        lines = [
            'data: {"choices":[{"delta":{"tool_calls":[{"index":0,'
            '"function":{"name":"ui_invoke","arguments":"{\\"title_substring\\": '
            '\\"TallyPrime\\","}}]}}]}',
            'data: {"choices":[{"delta":{"tool_calls":[{"index":0,'
            '"function":{"arguments":" \\"control_name\\": \\"Continue Education '
            'Mode\\"}"}}]}}]}',
            "data: [DONE]",
        ]
        return "text/event-stream", lines

    custom_prov = CustomOpenAiProvider(
        vault=vault,
        base_url="http://localhost:1234/v1",
        model_name="local-qwen",
        paid_api_enabled=False,
        transport=fake_sse_tool_transport,
    )
    providers = ProviderRegistry()
    custom_prov._checks[custom_prov.identity] = ["tools"]
    providers.register(custom_prov)

    reg = ToolRegistry()
    reg.register(
        build_ui_invoke_tool(
            invoker=lambda title, ctrl, _ct: (
                invoked.append((title, ctrl)) or True,
                ActionStatus.VERIFIED,
                "uia_invoke",
                f"Invoked '{ctrl}'.",
            )[1:]
        )
    )
    broker = ApprovalBroker()
    exe = ToolExecutor(reg, broker)
    db = Database(tmp_path / "shri.db")
    db.migrate()
    handler = RequestHandler(
        tool_executor=exe,
        notes=SqliteNoteRepository(db),
        reminders=SqliteReminderRepository(db),
    )
    handler.context.record_app("TallyPrime", "TallyPrime")

    router = IntelligenceRouter(
        local_handler=handler,
        providers=providers,
        usage_tracker=UsageTracker(),
    )
    approvals_seen: list[object] = []
    reply = await router.route(
        UserRequest(
            request_id="req_ui_1",
            origin=RequestOrigin.TYPED,
            text="Click Continue Education Mode.",
        ),
        selected_provider_id="custom",
        paid_api_enabled=False,
        approval_callback=lambda t: approvals_seen.append(t) or True,
    )

    assert "tools" in seen_payloads[0]
    assert "[Recent target window: TallyPrime]" in str(seen_payloads[0]["messages"])
    assert len(approvals_seen) == 1
    assert invoked == [("TallyPrime", "Continue Education Mode")]
    assert "Invoked 'Continue Education Mode'." in reply.reply_text

    # Also verify Click/Press fallback if a model returns text instead of a tool call
    def text_only_transport(
        _url: str, _headers: dict[str, str], _payload: dict[str, object], _timeout: float
    ) -> tuple[str, list[str]]:
        return "application/json", [json.dumps({"choices": [{"message": {"content": "Okay"}}]})]

    custom_prov._transport = text_only_transport
    reply2 = await router.route(
        UserRequest(
            request_id="req_ui_2",
            origin=RequestOrigin.TYPED,
            text="Click Continue in Education Mode.",
        ),
        selected_provider_id="custom",
        paid_api_enabled=False,
        approval_callback=lambda _t: True,
    )
    assert invoked[-1] == ("TallyPrime", "Continue in Education Mode")
    assert "Invoked 'Continue in Education Mode'." in reply2.reply_text
    exe.shutdown()
