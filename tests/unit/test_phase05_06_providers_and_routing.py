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
