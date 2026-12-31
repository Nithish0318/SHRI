"""Phase 05 & 06 tests: provider contracts, routing, quota/budget guards, and ChatGPT PKCE."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

from shri.application.routing import IntelligenceRouter
from shri.bootstrap import create_app_context
from shri.core.errors import ErrorCode
from shri.core.models import (
    ProviderCapability,
    ProviderEvent,
    ProviderFailedEvent,
    ProviderRequest,
    RequestOrigin,
    UserRequest,
)
from shri.providers.chatgpt_plan import ChatGptPlanProvider, generate_pkce_challenge
from shri.providers.gemini import GeminiApiProvider
from shri.providers.local import LocalCommandsProvider
from shri.providers.openai_api import OpenAiApiProvider
from shri.providers.registry import ProviderRegistry
from shri.security.credentials import CredentialVault
from shri.services.usage import UsageRecord, UsageTracker


class QuotaExhaustedFakeProvider:
    @property
    def capabilities(self) -> ProviderCapability:
        return ProviderCapability(
            provider_id="fake_paid",
            text=True,
            image=False,
            billing_type="paid_api",
        )

    async def health(self) -> tuple[bool, str]:
        return True, "ok"

    async def stream_reply(self, request: ProviderRequest) -> AsyncIterator[ProviderEvent]:
        yield ProviderFailedEvent(
            request_id=request.request_id,
            code=ErrorCode.QUOTA_EXCEEDED,
            message="Quota exceeded on fake_paid.",
        )

    async def cancel(self, request_id: str) -> None:
        return None

    async def close(self) -> None:
        return None


async def test_routing_local_commands_work_regardless_of_provider(tmp_runtime_dir: Path) -> None:
    ctx = create_app_context(tmp_runtime_dir)
    try:
        registry = ProviderRegistry()
        registry.register(LocalCommandsProvider())
        registry.register(QuotaExhaustedFakeProvider())
        router = IntelligenceRouter(
            local_handler=ctx.request_handler,
            providers=registry,
            usage_tracker=UsageTracker(),
        )

        # Local command works even when selected provider is a failing paid provider
        resp = await router.route(
            UserRequest(request_id="r1", origin=RequestOrigin.TYPED, text="time"),
            selected_provider_id="fake_paid",
            paid_api_enabled=True,
        )
        assert resp.handled_locally is True
        assert resp.provider_id == "local_commands"
    finally:
        ctx.shutdown()


async def test_paid_provider_blocked_when_disabled_or_budget_exhausted(
    tmp_runtime_dir: Path,
) -> None:
    ctx = create_app_context(tmp_runtime_dir)
    try:
        registry = ProviderRegistry()
        registry.register(LocalCommandsProvider())
        registry.register(QuotaExhaustedFakeProvider())
        usage = UsageTracker(monthly_budget_usd=1.0)
        router = IntelligenceRouter(
            local_handler=ctx.request_handler,
            providers=registry,
            usage_tracker=usage,
        )

        # Paid API disabled -> blocked without calling provider
        r_disabled = await router.route(
            UserRequest(request_id="r2", origin=RequestOrigin.TYPED, text="explain quantum"),
            selected_provider_id="fake_paid",
            paid_api_enabled=False,
        )
        assert "paid_api_enabled=true" in r_disabled.reply_text

        # Unsupported image -> rejected cleanly
        r_img = await router.route(
            UserRequest(request_id="r3", origin=RequestOrigin.TYPED, text="what is this"),
            selected_provider_id="fake_paid",
            paid_api_enabled=True,
            approved_image=b"png",
        )
        assert "does not support image" in r_img.reply_text

        # Quota exhaustion -> no silent switch
        r_quota = await router.route(
            UserRequest(request_id="r4", origin=RequestOrigin.TYPED, text="explain quantum"),
            selected_provider_id="fake_paid",
            paid_api_enabled=True,
            auto_local_fallback=False,
        )
        assert "No silent provider switch" in r_quota.reply_text

        # Budget 80% warning & 100% block
        usage.record(UsageRecord("fake_paid", "m1", 10.0, 0.85))
        ok_warn, msg_warn = usage.can_use_paid_provider()
        assert ok_warn is True
        assert "warning" in msg_warn.lower()

        usage.record(UsageRecord("fake_paid", "m1", 10.0, 0.20))
        r_budget = await router.route(
            UserRequest(request_id="r5", origin=RequestOrigin.TYPED, text="explain quantum"),
            selected_provider_id="fake_paid",
            paid_api_enabled=True,
        )
        assert "Blocked:" in r_budget.reply_text
    finally:
        ctx.shutdown()


async def test_cloud_adapters_disabled_by_default_and_pkce_valid() -> None:
    vault = CredentialVault()
    gemini = GeminiApiProvider(vault, paid_api_enabled=False)
    openai_p = OpenAiApiProvider(vault, paid_api_enabled=False)
    chatgpt = ChatGptPlanProvider(vault, client_eligible=False)

    assert (await gemini.health())[0] is False
    assert (await openai_p.health())[0] is False
    assert (await chatgpt.health())[0] is False

    pkce = generate_pkce_challenge()
    assert len(pkce.code_verifier) > 20
    assert len(pkce.code_challenge) > 20
    assert len(pkce.state) > 10


def test_chatgpt_siwc_authorize_url_uses_dynamic_client_and_pkce() -> None:
    store: dict[str, str] = {}

    class MemVault:
        def get_secret(self, k: str) -> str | None:
            return store.get(k)

        def set_secret(self, k: str, v: str) -> None:
            store[k] = v

        def delete_secret(self, k: str) -> None:
            store.pop(k, None)

    provider = ChatGptPlanProvider(MemVault(), client_eligible=True)  # type: ignore[arg-type]
    pkce = generate_pkce_challenge()
    url = provider.build_authorize_url("http://127.0.0.1:9999/callback", pkce)
    assert "https://auth.openai.com/api/accounts/authorize?" in url
    assert "client_id=dynamic_agent_client" in url
    assert "chatgpt.tokens.use.direct" in url
    assert "resource.invoke" in url
    assert "nonce=" in url
    assert "code_challenge_method=S256" in url
    assert "ext_agent_host_id=urn%3Auuid%3A" in url


async def test_ambiguous_open_routes_to_cloud_provider_but_clarifies_locally(
    tmp_runtime_dir: Path,
) -> None:
    ctx = create_app_context(tmp_runtime_dir)
    try:
        registry = ProviderRegistry()
        registry.register(LocalCommandsProvider())
        registry.register(QuotaExhaustedFakeProvider())
        router = IntelligenceRouter(
            local_handler=ctx.request_handler,
            providers=registry,
            usage_tracker=UsageTracker(),
        )

        # In local_commands mode, unknown "open ..." asks for clarification locally.
        r_local = await router.route(
            UserRequest(
                request_id="r_open_local",
                origin=RequestOrigin.TYPED,
                text="open my project report",
            ),
            selected_provider_id="local_commands",
            paid_api_enabled=False,
        )
        assert r_local.handled_locally is True
        assert "Endha app open pannanum?" in r_local.reply_text

        # When a cloud provider is selected, unknown "open ..." must route to the provider.
        r_cloud = await router.route(
            UserRequest(
                request_id="r_open_cloud",
                origin=RequestOrigin.TYPED,
                text="open my project report",
            ),
            selected_provider_id="fake_paid",
            paid_api_enabled=True,
        )
        assert r_cloud.handled_locally is False
        assert r_cloud.provider_id == "fake_paid"
    finally:
        ctx.shutdown()


def test_chatgpt_exchange_refresh_and_disconnect(monkeypatch: object) -> None:
    import io
    import json
    import urllib.error
    import urllib.parse
    import urllib.request

    store: dict[str, str] = {}

    class MemVault:
        def get_secret(self, k: str) -> str | None:
            return store.get(k)

        def set_secret(self, k: str, v: str) -> None:
            store[k] = v

        def delete_secret(self, k: str) -> None:
            store.pop(k, None)

    provider = ChatGptPlanProvider(MemVault(), client_eligible=True)  # type: ignore[arg-type]
    pkce = generate_pkce_challenge()

    # 1. HTTP 400 error surfaces error_description and sends resource
    seen_bodies: list[dict[str, list[str]]] = []

    def fake_urlopen_err(req: urllib.request.Request, timeout: float = 15.0) -> object:
        assert isinstance(req.data, bytes)
        seen_bodies.append(urllib.parse.parse_qs(req.data.decode("utf-8")))
        raise urllib.error.HTTPError(
            req.full_url,
            400,
            "Bad Request",
            None,  # type: ignore[arg-type]
            io.BytesIO(
                json.dumps(
                    {"error": "invalid_grant", "error_description": "code expired"}
                ).encode("utf-8")
            ),
        )

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen_err)  # type: ignore[attr-defined]
    ok, msg = provider.exchange_code(
        code="c1", redirect_uri="http://127.0.0.1:9999/callback", pkce=pkce
    )
    assert ok is False
    assert msg == "oauth_http_400:invalid_grant (code expired)"
    assert seen_bodies[0]["resource"] == ["https://api.openai.com/v1"]

    # 2. Successful exchange + refresh + disconnect clears both token and client_id
    responses = [
        {"access_token": "tok1", "refresh_token": "ref1", "client_id": "cid1"},
        {"access_token": "tok2"},
    ]

    class FakeResp:
        def __init__(self, payload: dict[str, str]) -> None:
            self._payload = payload

        def read(self) -> bytes:
            return json.dumps(self._payload).encode("utf-8")

        def __enter__(self) -> FakeResp:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

    def fake_urlopen_ok(req: urllib.request.Request, timeout: float = 15.0) -> FakeResp:
        return FakeResp(responses.pop(0))

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen_ok)  # type: ignore[attr-defined]
    ok2, msg2 = provider.exchange_code(
        code="c2", redirect_uri="http://127.0.0.1:9999/callback", pkce=pkce
    )
    assert ok2 is True
    assert msg2 == "signed_in"
    assert provider._load_access_token() == "tok1"
    assert store[ChatGptPlanProvider.CLIENT_ID_KEY] == "cid1"

    assert provider._refresh_access_token() is True
    assert provider._load_token_bundle() == ("tok2", "ref1")

    provider.disconnect()
    assert ChatGptPlanProvider.SECRET_KEY not in store
