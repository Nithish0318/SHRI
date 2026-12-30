"""ChatGPT subscription (Sign in with ChatGPT) OAuth 2.0 PKCE + Responses adapter."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import html
import http.server
import importlib.util
import json
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import webbrowser
from collections.abc import AsyncIterator
from dataclasses import dataclass

from shri.core.errors import ErrorCode
from shri.core.models import (
    ProviderCapability,
    ProviderCompletedEvent,
    ProviderEvent,
    ProviderFailedEvent,
    ProviderRequest,
    TextDeltaEvent,
    ToolProposalEvent,
)
from shri.security.credentials import CredentialVault, CredentialVaultError

AUTH_ENDPOINT = "https://auth.openai.com/api/accounts/authorize"
TOKEN_ENDPOINT = "https://auth.openai.com/api/accounts/oauth/token"
DYNAMIC_CLIENT_ID = "dynamic_agent_client"
SIWC_SCOPES = "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"
SIWC_RESOURCE = "https://api.openai.com/v1"


@dataclass(frozen=True, slots=True)
class PkceChallenge:
    """OAuth 2.0 PKCE state, OIDC nonce, and verifier pair."""

    state: str
    nonce: str
    code_verifier: str
    code_challenge: str


def generate_pkce_challenge() -> PkceChallenge:
    """Create a cryptographically random PKCE verifier, S256 challenge, state, and nonce."""
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return PkceChallenge(
        state=secrets.token_urlsafe(24),
        nonce=secrets.token_urlsafe(24),
        code_verifier=verifier,
        code_challenge=challenge,
    )


class ChatGptPlanProvider:
    """Official Sign in with ChatGPT (PKCE) adapter for eligible Plus/Pro plan usage."""

    SECRET_KEY = "chatgpt_plan_token"
    HOST_ID_KEY = "chatgpt_plan_host_id"
    CLIENT_ID_KEY = "chatgpt_plan_client_id"

    def __init__(
        self,
        vault: CredentialVault,
        *,
        model_id: str = "gpt-6.2-sol",
        client_eligible: bool = True,
    ) -> None:
        self._vault = vault
        self._refresh_lock = threading.Lock()
        self._tasks: dict[str, asyncio.Task[object]] = {}
        self._model_id = model_id
        self._client_eligible = client_eligible

    @property
    def model_id(self) -> str:
        return self._model_id

    def set_model(self, model_id: str) -> None:
        """Select the model ID for ChatGPT subscription requests."""
        if model_id.strip():
            self._model_id = model_id.strip()

    def discover_models(self) -> list[str]:
        """List visible model slugs in account catalog order."""
        token = self._load_access_token()
        if not token:
            return []
        try:
            from openai import OpenAI

            with OpenAI(api_key=token, base_url=SIWC_RESOURCE, timeout=5, max_retries=0) as client:
                catalog = json.loads(client.models.with_raw_response.list().text)
                return [
                    m["slug"]
                    for m in catalog["models"]
                    if m.get("visibility") == "list" and m.get("slug")
                ]
        except Exception:
            return []

    @property
    def capabilities(self) -> ProviderCapability:
        return ProviderCapability(
            provider_id="chatgpt_plan",
            text=True,
            image=False,
            tools=True,
            native_audio=False,
            offline=False,
            billing_type="subscription",
        )

    def _get_or_create_host_id(self) -> str:
        existing = self._vault.get_secret(self.HOST_ID_KEY)
        if existing:
            if existing.startswith("urn:"):
                return existing
            upgraded = f"urn:uuid:{existing}"
            self._vault.set_secret(self.HOST_ID_KEY, upgraded)
            return upgraded
        new_id = f"urn:uuid:{uuid.uuid4()}"
        self._vault.set_secret(self.HOST_ID_KEY, new_id)
        return new_id

    def build_authorize_url(self, redirect_uri: str, pkce: PkceChallenge) -> str:
        """Build the official Sign in with ChatGPT PKCE authorization URL."""
        host_id = self._get_or_create_host_id()
        client_id = self._vault.get_secret(self.CLIENT_ID_KEY) or DYNAMIC_CLIENT_ID
        params = {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "scope": SIWC_SCOPES,
            "resource": SIWC_RESOURCE,
            "state": pkce.state,
            "nonce": pkce.nonce,
            "code_challenge": pkce.code_challenge,
            "code_challenge_method": "S256",
            "agent_name_hint": "SHRI",
            "ext_agent_host_id": host_id,
        }
        return f"{AUTH_ENDPOINT}?{urllib.parse.urlencode(params)}"

    def _post_token_request(self, params: dict[str, str]) -> tuple[dict[str, object] | None, str]:
        """POST form-encoded parameters to the OAuth token endpoint."""
        body = urllib.parse.urlencode(params).encode("utf-8")
        req = urllib.request.Request(
            TOKEN_ENDPOINT,
            data=body,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=15.0) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
                return (payload if isinstance(payload, dict) else {}), "ok"
        except urllib.error.HTTPError as exc:
            detail = f"oauth_http_{exc.code}"
            try:
                error = json.loads(exc.read())
            except (ValueError, OSError):
                return None, detail
            if isinstance(error, dict) and error.get("error") == "invalid_grant":
                detail += ":invalid_grant"
                if error.get("error_description") == "code expired":
                    detail += " (code expired)"
            return None, detail
        except Exception as exc:
            return None, f"oauth_error:{type(exc).__name__}"

    def _save_token_payload(
        self,
        payload: dict[str, object],
        *,
        fallback_refresh_token: str | None = None,
    ) -> tuple[bool, str]:
        """Persist OAuth access/refresh tokens and optional client_id to CredentialVault."""
        access_token = payload.get("access_token")
        if not isinstance(access_token, str) or not access_token:
            return False, "missing_access_token"

        refresh_token = payload.get("refresh_token") or fallback_refresh_token
        token_bundle = {
            "access_token": access_token,
            "refresh_token": refresh_token,
        }
        self._vault.set_secret(self.SECRET_KEY, json.dumps(token_bundle))
        issued_client_id = payload.get("client_id")
        if isinstance(issued_client_id, str) and issued_client_id:
            self._vault.set_secret(self.CLIENT_ID_KEY, issued_client_id)
        return True, "signed_in"

    def exchange_code(
        self, *, code: str, redirect_uri: str, pkce: PkceChallenge
    ) -> tuple[bool, str]:
        """Exchange authorization code for access/refresh tokens and store in CredentialVault."""
        client_id = self._vault.get_secret(self.CLIENT_ID_KEY) or DYNAMIC_CLIENT_ID
        payload, detail = self._post_token_request(
            {
                "grant_type": "authorization_code",
                "client_id": client_id,
                "code": code,
                "redirect_uri": redirect_uri,
                "code_verifier": pkce.code_verifier,
                "resource": SIWC_RESOURCE,
            }
        )
        if payload is None:
            return False, detail
        return self._save_token_payload(payload)

    def sign_in_interactive(self, timeout_seconds: float = 120.0) -> tuple[bool, str]:
        """Run loopback OAuth 2.0 PKCE browser sign-in flow and save tokens in vault."""
        pkce = generate_pkce_challenge()
        result_box: dict[str, str] = {}
        done_event = threading.Event()

        class _CallbackHandler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                parsed = urllib.parse.urlparse(self.path)
                if parsed.path != "/callback":
                    self.send_response(404)
                    self.end_headers()
                    return
                qs = urllib.parse.parse_qs(parsed.query)
                if "error" in qs:
                    err = qs["error"][0]
                    result_box["error"] = err
                    body_html = (
                        f"<html><body><h3>SHRI: Sign in failed ({html.escape(err)}). "
                        f"You may close this tab.</h3></body></html>"
                    )
                elif "code" in qs and "state" in qs:
                    result_box["code"] = qs["code"][0]
                    result_box["state"] = qs["state"][0]
                    if "client_id" in qs and qs["client_id"][0]:
                        result_box["client_id"] = qs["client_id"][0]
                    body_html = (
                        "<html><body><h3>SHRI: Sign in received. "
                        "Check SHRI for connection status.</h3></body></html>"
                    )
                else:
                    body_html = (
                        "<html><body><h3>SHRI: Missing authorization code. "
                        "You may close this tab.</h3></body></html>"
                    )
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(body_html.encode("utf-8"))
                done_event.set()

            def log_message(self, _format: str, *_args: object) -> None:
                return

        server = http.server.HTTPServer(("127.0.0.1", 0), _CallbackHandler)
        port = server.server_address[1]
        redirect_uri = f"http://127.0.0.1:{port}/callback"
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = self.build_authorize_url(redirect_uri, pkce)
            webbrowser.open(url)
            if not done_event.wait(timeout=timeout_seconds):
                return False, "sign_in_timed_out"
        finally:
            server.shutdown()
            server.server_close()

        if "error" in result_box:
            return False, "oauth_denied"
        if result_box.get("state") != pkce.state:
            return False, "invalid_oauth_state"
        code = result_box.get("code")
        if not code:
            return False, "missing_auth_code"
        callback_client_id = result_box.get("client_id")
        if callback_client_id:
            self._vault.set_secret(self.CLIENT_ID_KEY, callback_client_id)
        return self.exchange_code(code=code, redirect_uri=redirect_uri, pkce=pkce)

    def _load_token_bundle(self) -> tuple[str | None, str | None]:
        raw = self._vault.get_secret(self.SECRET_KEY)
        if not raw:
            return None, None
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                access = parsed.get("access_token")
                refresh = parsed.get("refresh_token")
                return (
                    access if isinstance(access, str) else None,
                    refresh if isinstance(refresh, str) else None,
                )
        except ValueError:
            return raw, None
        return None, None

    def _load_access_token(self) -> str | None:
        # Decode only an expiry hint. The server validates the token and permissions.
        with self._refresh_lock:
            access, refresh = self._load_token_bundle()
            if access and refresh and access.count(".") == 2:
                try:
                    payload = json.loads(base64.urlsafe_b64decode(access.split(".")[1] + "==="))
                    expires = float(payload["exp"])
                except (ValueError, KeyError, TypeError):
                    return access
                if expires <= time.time() + 60:
                    if not self._refresh_access_token():
                        return None
                    access, _ = self._load_token_bundle()
            return access

    def _refresh_access_token(self) -> bool:
        """Attempt to refresh the OAuth access token using the stored refresh token."""
        _, refresh_token = self._load_token_bundle()
        if not refresh_token:
            return False
        client_id = self._vault.get_secret(self.CLIENT_ID_KEY) or DYNAMIC_CLIENT_ID
        payload, _ = self._post_token_request(
            {
                "grant_type": "refresh_token",
                "client_id": client_id,
                "refresh_token": refresh_token,
                "resource": SIWC_RESOURCE,
            }
        )
        if payload is None:
            return False
        ok, _ = self._save_token_payload(payload, fallback_refresh_token=refresh_token)
        return ok

    async def health(self) -> tuple[bool, str]:
        if not self._client_eligible:
            return (
                False,
                "ineligible_personal_build: official Sign in with ChatGPT "
                "client registration required",
            )
        if importlib.util.find_spec("openai") is None:
            return False, "openai_sdk_not_installed"
        try:
            token = self._load_access_token()
        except CredentialVaultError as exc:
            return False, f"vault_unavailable:{type(exc).__name__}"
        if not token:
            return False, "not_signed_in"
        return True, "eligible_and_signed_in"

    def disconnect(self) -> None:
        """Remove stored subscription tokens from Credential Manager."""
        self._vault.delete_secret(self.SECRET_KEY)

    async def stream_reply(self, request: ProviderRequest) -> AsyncIterator[ProviderEvent]:
        ok, reason = await self.health()
        if not ok or request.cancellation.is_cancelled:
            yield ProviderFailedEvent(
                request_id=request.request_id,
                code=ErrorCode.CANCELLED if ok else ErrorCode.PERMISSION_DENIED,
                message="Cancelled" if ok else reason,
            )
            return
        from openai import AsyncOpenAI

        from shri.providers.plan_tools import functions

        code = ErrorCode.PROVIDER_UNAVAILABLE
        message = "ChatGPT stream interrupted."
        task = asyncio.current_task()
        if task:
            self._tasks[request.request_id] = task
            request.cancellation.on_cancel(lambda: self._cancel_request(request.request_id))
        try:
            for attempt in range(2):
                token = self._load_access_token()
                if not token:
                    message = "Sign in to ChatGPT again."
                    break
                try:
                    async with AsyncOpenAI(
                        api_key=token, base_url=SIWC_RESOURCE, timeout=35, max_retries=0
                    ) as client:
                        stream = await client.responses.create(
                            model=self._model_id,
                            input=[{"role": "user", "content": request.context_text}],
                            instructions=(
                                "Answer in the user's language including Tamil or Tanglish. "
                                "Call one function only for an explicit command. "
                                "Never claim actions succeeded yourself."
                            ),
                            store=False,
                            stream=True,
                            tools=functions(request.allowed_tool_names),
                        )
                        async with stream:
                            async for event in stream:
                                if request.cancellation.is_cancelled:
                                    code, message = ErrorCode.CANCELLED, "Cancelled"
                                    break
                                if event.type == "response.output_text.delta":
                                    yield TextDeltaEvent(
                                        request_id=request.request_id, delta=event.delta
                                    )
                                elif event.type == "response.completed":
                                    calls = [
                                        item
                                        for item in event.response.output
                                        if item.type == "function_call"
                                    ]
                                    if calls:
                                        if (
                                            len(calls) != 1
                                            or calls[0].name not in request.allowed_tool_names
                                        ):
                                            break
                                        args = json.loads(calls[0].arguments)
                                        if not isinstance(args, dict):
                                            break
                                        yield ToolProposalEvent(
                                            request_id=request.request_id,
                                            tool_name=calls[0].name,
                                            arguments=args,
                                        )
                                    elif not event.response.output_text:
                                        break
                                    yield ProviderCompletedEvent(
                                        request_id=request.request_id,
                                        full_text=event.response.output_text or "",
                                    )
                                    return
                                elif event.type in (
                                    "response.failed",
                                    "response.incomplete",
                                    "error",
                                ):
                                    message = "ChatGPT response failed or incomplete."
                                    if "subscription_sharing_usage" in str(event):
                                        code, message = (
                                            ErrorCode.QUOTA_EXCEEDED,
                                            "Check ChatGPT plan usage limits.",
                                        )
                                    break
                    break
                except Exception as exc:
                    status = getattr(exc, "status_code", None)
                    if status == 401 and not attempt:
                        with self._refresh_lock:
                            if (
                                self._load_token_bundle()[0] != token
                                or self._refresh_access_token()
                            ):
                                continue
                    if status == 429:
                        code = ErrorCode.QUOTA_EXCEEDED
                    message = (
                        f"ChatGPT plan HTTP {status}"
                        if isinstance(status, int)
                        else "ChatGPT plan request failed."
                    )
                    break
        except asyncio.CancelledError:
            code, message = ErrorCode.CANCELLED, "Cancelled"
        finally:
            self._tasks.pop(request.request_id, None)
        yield ProviderFailedEvent(request_id=request.request_id, code=code, message=message)

    def stop(self) -> None:
        for key in list(self._tasks):
            self._cancel_request(key)

    def _cancel_request(self, request_id: str) -> None:
        task = self._tasks.get(request_id)
        if task and not task.done() and not task.get_loop().is_closed():
            task.get_loop().call_soon_threadsafe(task.cancel)

    async def cancel(self, request_id: str) -> None:
        self._cancel_request(request_id)

    async def close(self) -> None:
        self.stop()
