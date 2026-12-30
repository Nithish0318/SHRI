import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from shri.application.handle_request import RequestHandler
from shri.core.models import (
    ProviderCompletedEvent,
    ProviderFailedEvent,
    ProviderRequest,
    RequestOrigin,
    UserRequest,
)
from shri.providers.chatgpt_plan import ChatGptPlanProvider
from shri.tools.youtube import select_video


@pytest.mark.parametrize(
    "text,query",
    [
        (
            "Play a Hiphop Tamizha song from Meesaya Murukku on YouTube.",
            "a Hiphop Tamizha song from Meesaya Murukku",
        ),
        ("YouTube la nature video play pannu", "nature video"),
        ("யூடியூபில் மழை பாடல் போடு", "மழை பாடல்"),
    ],
)
def test_dynamic_video(text: str, query: str) -> None:
    executor = MagicMock()
    handler = RequestHandler(tool_executor=executor, notes=MagicMock(), reminders=MagicMock())
    handler.handle(UserRequest("abc", RequestOrigin.SPOKEN, text))
    kwargs = executor.execute_request.call_args.kwargs
    assert kwargs["tool_name"] == "youtube_play"
    assert kwargs["raw_args"] == {"query": query}


def test_match_only_video_links() -> None:
    results = [
        {"href": "/watch?v=12345678901", "title": "Nature"},
        {"href": "/watch?v=12345678902&list=abc", "title": "Ocean nature"},
    ]
    assert select_video("Ocean nature", results)[0] == "12345678902"
    with pytest.raises(ValueError):
        select_video("Flowers", results)
    with pytest.raises(ValueError):
        select_video(
            "Ocean", [{"href": "https://example.org/watch?v=12345678902", "title": "Ocean"}]
        )


def test_refresh_expired_before_request() -> None:
    vault = MagicMock()
    vault.get_secret.side_effect = [
        json.dumps({"access_token": "x.eyJleHAiOjF9.x", "refresh_token": "old"}),
        json.dumps({"access_token": "fresh"}),
    ]
    provider = ChatGptPlanProvider(vault)
    from unittest.mock import patch

    with patch.object(provider, "_refresh_access_token", return_value=True) as refresh:
        assert provider._load_access_token() == "fresh"
        refresh.assert_called_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("completed", [True, False])
async def test_plan_terminal_event(monkeypatch: pytest.MonkeyPatch, completed: bool) -> None:
    vault = MagicMock()
    vault.get_secret.return_value = "test-token"
    provider = ChatGptPlanProvider(vault)
    client = MagicMock()
    monkeypatch.setattr("openai.AsyncOpenAI", client)
    stream = MagicMock()
    events = [SimpleNamespace(type="response.output_text.delta", delta="hi")]
    if completed:
        events.append(
            SimpleNamespace(
                type="response.completed", response=SimpleNamespace(output=[], output_text="hi")
            )
        )
    stream.__aiter__.return_value = events
    create = AsyncMock(return_value=stream)
    client.return_value.__aenter__.return_value.responses.create = create
    req = ProviderRequest("test", "text", "hello")
    output = [e async for e in provider.stream_reply(req)]
    assert create.call_args.kwargs["store"] is False
    assert create.call_args.kwargs["stream"] is True
    assert isinstance(output[-1], ProviderCompletedEvent if completed else ProviderFailedEvent)


def test_worker_denial_is_preserved() -> None:
    from shri.security.policy import PermissionDecision
    from shri.ui.studio.host import StudioWindow

    window = MagicMock()
    window._force_quit = False

    def deny(ticket, done, box):
        box.append(PermissionDecision.DENY)
        done.set()

    window._approval_requested.emit.side_effect = deny
    assert StudioWindow.approve_ticket_from_worker(window, MagicMock()) is PermissionDecision.DENY
