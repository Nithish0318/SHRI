"""Tests for hybrid OCR observation, ui_click/ui_key/ui_scroll, and multi-step agent loop."""

from __future__ import annotations

import json
from pathlib import Path

from shri.application.execute_tool import ToolExecutor
from shri.application.handle_request import RequestHandler
from shri.application.routing import IntelligenceRouter
from shri.core.models import ActionStatus, RequestOrigin, UserRequest
from shri.memory.database import Database
from shri.memory.repositories.local_store import SqliteNoteRepository, SqliteReminderRepository
from shri.providers.custom import CustomOpenAiProvider
from shri.providers.registry import ProviderRegistry
from shri.security.approvals import ApprovalBroker
from shri.security.credentials import CredentialVault
from shri.services.usage import UsageTracker
from shri.tools.desktop import (
    UiClickArgs,
    UiKeyArgs,
    UiScrollArgs,
    build_ui_click_tool,
    build_ui_inspect_tool,
    build_ui_key_tool,
    build_ui_scroll_tool,
    build_ui_type_tool,
)
from shri.tools.registry import ToolRegistry
from shri.tools.win_ocr import OcrLineItem, find_ocr_target


class _InMemoryVault(CredentialVault):
    def __init__(self) -> None:
        self._data: dict[str, str] = {}

    def set_secret(self, key: str, value: str) -> None:
        self._data[key] = value

    def get_secret(self, key: str) -> str | None:
        return self._data.get(key)


def test_find_ocr_target_matching() -> None:
    lines = [
        OcrLineItem(text="TallyPrime", cx=100, cy=20, left=10, top=10, width=180, height=20),
        OcrLineItem(
            text="Continue in Educational Mode",
            cx=400,
            cy=320,
            left=280,
            top=305,
            width=240,
            height=30,
        ),
    ]
    hit = find_ocr_target(lines, "Continue Education Mode")
    assert hit is not None
    assert (hit.cx, hit.cy) == (400, 320)


def test_ui_click_ocr_bounds_and_foreground_guard() -> None:
    clicks: list[tuple[int, int, str]] = []
    tool = build_ui_click_tool(
        window_resolver=lambda _t: (
            500,
            "Inbox - Gmail - Google Chrome",
            "chrome.exe",
            (100, 50, 1200, 800),
        ),
        ocr_finder=lambda _hwnd, q: (250, 90) if "search" in q.lower() else None,
        clicker=lambda x, y, btn: clicks.append((x, y, btn)) or True,
        foreground_checker=lambda: (500, "Inbox - Gmail - Google Chrome", "chrome.exe"),
    )

    st, ev, _ = tool.execute(UiClickArgs(title_substring="Chrome", text_query="Search mail"))
    assert st == ActionStatus.VERIFIED
    assert ev == "clicked:250,90"
    assert clicks == [(350, 140, "left")]  # 100+250, 50+90

    # Out of bounds rejected
    st_oob, ev_oob, _ = tool.execute(UiClickArgs(title_substring="Chrome", x=5000, y=90))
    assert st_oob == ActionStatus.FAILED and ev_oob == "out_of_bounds"

    # Terminal window blocked
    term_tool = build_ui_click_tool(
        window_resolver=lambda _t: (600, "PowerShell", "powershell.exe", (0, 0, 800, 600)),
        clicker=lambda *_a: True,
        foreground_checker=lambda: (600, "PowerShell", "powershell.exe"),
    )
    st_term, ev_term, _ = term_tool.execute(UiClickArgs(title_substring="PowerShell", x=10, y=10))
    assert st_term == ActionStatus.DENIED and ev_term == "blocked_foreground_process"


def test_ui_key_and_scroll_guards() -> None:
    keys_sent: list[str] = []
    key_tool = build_ui_key_tool(
        foreground_checker=lambda: (500, "Inbox - Gmail - Google Chrome", "chrome.exe"),
        key_sender=lambda seq: keys_sent.append(seq) or True,
    )
    st, _, _ = key_tool.execute(UiKeyArgs(title_substring="Chrome", keys="enter"))
    assert st == ActionStatus.VERIFIED and keys_sent == ["{ENTER}"]

    st_bad, ev_bad, _ = key_tool.execute(UiKeyArgs(title_substring="Chrome", keys="win+r"))
    assert st_bad == ActionStatus.DENIED and ev_bad == "unsupported_key"

    scrolled: list[tuple[int, int, int]] = []
    scroll_tool = build_ui_scroll_tool(
        window_resolver=lambda _t: (500, "Chrome", "chrome.exe", (100, 100, 800, 600)),
        scroller=lambda x, y, dist: scrolled.append((x, y, dist)) or True,
    )
    st_sc, _, _ = scroll_tool.execute(
        UiScrollArgs(title_substring="Chrome", direction="down", clicks=4)
    )
    assert st_sc == ActionStatus.VERIFIED and scrolled == [(500, 400, -4)]


async def test_multi_step_gmail_filter_agent_loop(tmp_path: Path) -> None:
    actions_log: list[str] = []
    turn = 0

    def fake_agent_transport(
        _url: str, _headers: dict[str, str], _payload: dict[str, object], _timeout: float
    ) -> tuple[str, list[str]]:
        nonlocal turn
        turn += 1
        if turn == 1:
            tc = {"name": "ui_inspect", "arguments": json.dumps({"title_substring": "Chrome"})}
        elif turn == 2:
            tc = {
                "name": "ui_click",
                "arguments": json.dumps({"title_substring": "Chrome", "text_query": "Search mail"}),
            }
        elif turn == 3:
            tc = {
                "name": "ui_type",
                "arguments": json.dumps({"title_substring": "Chrome", "text": "newer_than:1d"}),
            }
        elif turn == 4:
            tc = {
                "name": "ui_key",
                "arguments": json.dumps({"title_substring": "Chrome", "keys": "enter"}),
            }
        else:
            return "application/json", [
                json.dumps(
                    {"choices": [{"message": {"content": "Filtered today's emails in Gmail."}}]}
                )
            ]
        return "application/json", [
            json.dumps({"choices": [{"message": {"tool_calls": [{"function": tc}]}}]})
        ]

    prov = CustomOpenAiProvider(
        vault=_InMemoryVault(),
        base_url="https://api.example.com/v1",
        model_name="agent-model",
        transport=fake_agent_transport,
    )
    prov._checks[prov.identity] = ["tools", "stream"]
    providers = ProviderRegistry()
    providers.register(prov)

    reg = ToolRegistry()
    reg.register(
        build_ui_inspect_tool(
            inspector=lambda _t, _l: (
                actions_log.append("inspect") or True,
                ActionStatus.VERIFIED,
                "controls=1",
                "[OCR] Search mail @ (300,80)",
            )[1:]
        )
    )
    reg.register(
        build_ui_click_tool(
            window_resolver=lambda _t: (
                500,
                "Gmail - Google Chrome",
                "chrome.exe",
                (0, 0, 1280, 800),
            ),
            ocr_finder=lambda _h, _q: (300, 80),
            clicker=lambda x, y, _b: actions_log.append(f"click:{x},{y}") or True,
            foreground_checker=lambda: (500, "Gmail - Google Chrome", "chrome.exe"),
        )
    )
    reg.register(
        build_ui_type_tool(
            foreground_checker=lambda: (500, "Gmail - Google Chrome", "chrome.exe"),
            chunk_sender=lambda txt: actions_log.append(f"type:{txt}") or True,
        )
    )
    reg.register(
        build_ui_key_tool(
            foreground_checker=lambda: (500, "Gmail - Google Chrome", "chrome.exe"),
            key_sender=lambda k: actions_log.append(f"key:{k}") or True,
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
    router = IntelligenceRouter(
        local_handler=handler,
        providers=providers,
        usage_tracker=UsageTracker(),
    )

    reply = await router.route(
        UserRequest(
            request_id="gmail_filter_1",
            origin=RequestOrigin.TYPED,
            text="Filter today emails in Gmail",
        ),
        selected_provider_id="custom",
        paid_api_enabled=False,
        approval_callback=lambda _t: True,
    )

    assert actions_log == ["inspect", "click:300,80", "type:newer_than:1d", "key:{ENTER}"]
    assert reply.reply_text == "Pressed 'enter'."  # No evidence Gmail applied the filter.
    exe.shutdown()
