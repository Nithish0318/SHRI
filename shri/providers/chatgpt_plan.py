"""ChatGPT subscription (Sign in with ChatGPT) eligibility & PKCE scaffold."""

from __future__ import annotations

import base64
import hashlib
import secrets
from collections.abc import AsyncIterator
from dataclasses import dataclass

from shri.core.errors import ErrorCode
from shri.core.models import (
    ProviderCapability,
    ProviderEvent,
    ProviderFailedEvent,
    ProviderRequest,
)
from shri.security.credentials import CredentialVault, CredentialVaultError


@dataclass(frozen=True, slots=True)
class PkceChallenge:
    """OAuth 2.0 PKCE state and verifier pair."""

    state: str
    code_verifier: str
    code_challenge: str


def generate_pkce_challenge() -> PkceChallenge:
    """Create a cryptographically random PKCE verifier, S256 challenge, and state."""
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return PkceChallenge(
        state=secrets.token_urlsafe(24),
        code_verifier=verifier,
        code_challenge=challenge,
    )


class ChatGptPlanProvider:
    """Official Sign in with ChatGPT adapter; disabled unless eligibility is verified."""

    SECRET_KEY = "chatgpt_plan_token"

    def __init__(
        self,
        vault: CredentialVault,
        *,
        client_eligible: bool = False,
    ) -> None:
        self._vault = vault
        self._client_eligible = client_eligible

    @property
    def capabilities(self) -> ProviderCapability:
        return ProviderCapability(
            provider_id="chatgpt_plan",
            text=True,
            image=False,
            tools=False,
            native_audio=False,
            offline=False,
            billing_type="subscription",
        )

    async def health(self) -> tuple[bool, str]:
        if not self._client_eligible:
            return (
                False,
                "ineligible_personal_build: official Sign in with ChatGPT "
                "client registration required",
            )
        try:
            token = self._vault.get_secret(self.SECRET_KEY)
        except CredentialVaultError as exc:
            return False, f"vault_unavailable:{type(exc).__name__}"
        if not token:
            return False, "not_signed_in"
        return True, "eligible_and_signed_in"

    def disconnect(self) -> None:
        """Remove stored subscription token from Credential Manager."""
        self._vault.delete_secret(self.SECRET_KEY)

    async def stream_reply(self, request: ProviderRequest) -> AsyncIterator[ProviderEvent]:
        ok, reason = await self.health()
        if not ok:
            yield ProviderFailedEvent(
                request_id=request.request_id,
                code=ErrorCode.PERMISSION_DENIED,
                message=f"ChatGPT plan unavailable ({reason}).",
            )
            return
        yield ProviderFailedEvent(
            request_id=request.request_id,
            code=ErrorCode.PROVIDER_UNAVAILABLE,
            message="ChatGPT plan inference requires verified Responses endpoint configuration.",
        )

    async def cancel(self, request_id: str) -> None:
        return None

    async def close(self) -> None:
        return None
