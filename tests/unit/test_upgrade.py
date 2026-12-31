import base64
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from PySide6.QtGui import QImage
from shri.application.execute_tool import ToolExecutor
from shri.core.cancellation import CancellationToken, checkpoint
from shri.core.errors import ShriError
from shri.core.models import ActionStatus, ProviderCompletedEvent, ProviderRequest
from shri.providers.custom import CustomOpenAiProvider
from shri.security.access import Access
from shri.security.approvals import ApprovalBroker
from shri.security.credentials import CredentialVault
from shri.security.policy import RiskLevel
from shri.tools.registry import StrictToolArgs, ToolRegistry, ToolSpec
from shri.workflows.store import _sanitize_args_template


def test_stop_queue_running_and_duplicate():
    registry = ToolRegistry()
    entered = threading.Event()
    release = threading.Event()
    effects = []

    def run(args):
        entered.set()
        release.wait(1)
        checkpoint()
        effects.append(1)
        return ActionStatus.VERIFIED, "done", "done"

    registry.register(
        ToolSpec(
            "system_status",
            "test",
            StrictToolArgs,
            RiskLevel.LOW_RISK,
            "test",
            0.23,
            lambda _: "test",
            run,
        )
    )
    ex = ToolExecutor(registry, ApprovalBroker())

    def request(name, token):
        return ex.execute_request(
            request_id=name,
            source="typed",
            tool_name="system_status",
            raw_args={},
            cancellation=token,
        )

    try:
        with ThreadPoolExecutor(4) as pool:
            first = pool.submit(request, "a", CancellationToken())
            assert entered.wait(2)
            token = CancellationToken()
            queued = pool.submit(request, "b", token)
            time.sleep(0.04)
            token.cancel()
            assert queued.result(2).status == ActionStatus.CANCELLED
            assert first.result(2).status == ActionStatus.UNKNOWN
            release.set()
            results = list(pool.map(lambda _: request("c", CancellationToken()), range(4)))
            assert len(effects) == 1
            assert all(r.status == ActionStatus.VERIFIED for r in results)
    finally:
        release.set()
        ex.shutdown()


def test_persist_revoke_read_only(tmp_path: Path):
    a = Access(tmp_path / "access.json")
    a.save("Trusted Desktop", {"mouse", "screen", "apps"})
    assert Access(a.path).allows("navigate", {"field": False})
    assert not a.allows("navigate", {"field": True})
    a.save("Read Only", {"apps", "screen"})
    assert a.allows("ui_inspect", {})
    assert not a.allows("launch_app", {})
    a.save("Standard", set())
    assert not Access(a.path).has("mic")


@pytest.mark.parametrize(
    "bad",
    [{"text": "private"}, {"args": {"pin": "secret"}}, {"api_key": "{k}"}, {"query": ["contents"]}],
)
def test_no_workflow_literals(bad):
    with pytest.raises(ShriError):
        _sanitize_args_template(bad)


class Vault(CredentialVault):
    def __init__(self):
        self.values = {}

    def get_secret(self, key):
        return self.values.get(key)


async def test_real_http_capability_probe(tmp_path):
    seen = []

    class Server(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append(bool(self.headers.get("Authorization")))
            msg = {"content": "OK"}
            if self.path.endswith("/responses"):
                payload = json.dumps(
                    {
                        "status": "completed",
                        "output": [
                            {"type": "message", "content": [{"type": "output_text", "text": "OK"}]}
                        ],
                    }
                )
            else:
                content = body["messages"][0]["content"]
                if isinstance(content, list):
                    data = base64.b64decode(content[1]["image_url"]["url"].split(",")[1])
                    rgb = QImage.fromData(data).pixelColor(0, 0).name()
                    msg["content"] = {
                        "#ff0000": "red",
                        "#0000ff": "blue",
                        "#008000": "green",
                        "#ffff00": "yellow",
                        "#800080": "purple",
                    }[rgb]
                elif body.get("tools"):
                    msg = {"tool_calls": [{"function": {"name": "probe", "arguments": "{}"}}]}
                payload = json.dumps({"choices": [{"message": msg}]})
                if body.get("stream"):
                    payload = (
                        "data: " + json.dumps({"choices": [{"delta": msg}]}) + "\n\ndata: [DONE]\n"
                    )
            self.send_response(200)
            self.send_header(
                "Content-Type", "text/event-stream" if body["stream"] else "application/json"
            )
            self.end_headers()
            self.wfile.write(payload.encode())

    server = HTTPServer(("127.0.0.1", 0), Server)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        vault = Vault()
        url = f"http://127.0.0.1:{server.server_port}/v1"
        p = CustomOpenAiProvider(
            vault, base_url=url, model_name="fixture", profile=tmp_path / "caps.json"
        )
        assert not p.capabilities.tools
        vault.values[p.key_name(p.endpoint)] = "fixture"
        assert p.check_connection() == {"text", "stream", "image", "tools"}
        assert all(seen)
        p.configure(base_url=url + "/other")
        assert not p.capabilities.tools
        p.protocol = "Responses"
        events = [e async for e in p.stream_reply(ProviderRequest("r", "text", "Hi"))]
        assert isinstance(events[-1], ProviderCompletedEvent)
        assert not seen[-1]
    finally:
        server.shutdown()
        server.server_close()
        worker.join()


async def test_review_binds_sanitized_edits_to_destination():
    from shri.application.explain_screen import ExplainScreenUseCase

    sent = []

    async def transport(provider, text, image, cancel):
        sent.append((provider, text, image))
        return "ok"

    service = ExplainScreenUseCase(transport)
    preview = service.build_preview(preview_id="fixture", raw_excerpt="safe", provider_id="one")

    async def send(value, destination):
        return await service.submit(
            preview=preview,
            edited_text=value,
            chosen_provider_id=destination,
            confirmed=True,
            cancellation=CancellationToken(),
        )

    assert not (await send("test@example.com", "one")).sent
    assert not (await send("safe", "two")).sent
    assert not sent
    assert (await send("[REDACTED_EMAIL]", "one")).sent
    assert sent == [("one", "[REDACTED_EMAIL]", None)]


def test_trusted_mode_still_requires_single_use_approval():
    from shri.security.permission_manager import PermissionManager

    manager = PermissionManager()
    manager.access.save("Trusted Desktop", {"apps", "screen", "mouse", "keyboard"})
    asked = []

    def authorize(name, args):
        return manager.authorize(
            request_id=name,
            source="typed",
            tool_id=name,
            arguments=args,
            target="fixture",
            cancellation=CancellationToken(),
            preview_text="fixture",
            approval_callback=lambda t: asked.append(t) or False,
            fallback_risk=RiskLevel.MEDIUM_RISK,
        )

    assert authorize("navigate", {"target": "fixture", "label": "Next"}).allowed
    assert not asked
    assert not authorize("tally_submit_ledger", {}).allowed
    assert not authorize("ui_key", {"keys": "enter"}).allowed
    assert all(t.allowed_decisions == ("allow_once", "deny") for t in asked)
    assert len(asked) == 2


def test_cancel_during_effect_and_suppress_new_id_retry():
    registry = ToolRegistry()
    entered = threading.Event()
    release = threading.Event()
    effects = []

    def execute(args):
        entered.set()
        release.wait(3)
        checkpoint()
        effects.append("effect")
        return ActionStatus.VERIFIED, "done", "done"

    registry.register(
        ToolSpec(
            "volume_control",
            "test",
            StrictToolArgs,
            RiskLevel.LOW_RISK,
            "test",
            2,
            lambda _: "test",
            execute,
        )
    )
    ex = ToolExecutor(registry, ApprovalBroker())

    def submit(name, token):
        return ex.execute_request(
            request_id=name,
            source="typed",
            tool_name="volume_control",
            raw_args={},
            cancellation=token,
        )

    try:
        with ThreadPoolExecutor(1) as pool:
            token = CancellationToken()
            running = pool.submit(submit, "first", token)
            assert entered.wait(2)
            token.cancel()
            assert running.result(1).status == ActionStatus.UNKNOWN
            assert submit("retry", CancellationToken()).evidence == "in_progress"
    finally:
        release.set()
        ex.shutdown()
    assert effects == []
