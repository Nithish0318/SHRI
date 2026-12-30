"""ChatGPT subscription (Sign in with ChatGPT) OAuth 2.0 PKCE + Responses adapter."""

from __future__ import annotations

import base64
import hashlib
import html
import http.server
import importlib.util
import json
import secrets
import threading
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
    _FALLBACK_MODELS = (
        "gpt-6-luna",
        "gpt-6.2-sol",
        "gpt-6.1-sol",
        "gpt-6.3-astra",
        "gpt-6.1-terra",
    )
    AVAILABLE_MODELS = (
        "gpt-6-luna",
        "gpt-6.2-sol",
        "gpt-6.1-sol",
        "gpt-6.3-astra",
        "gpt-6.1-terra",
    )

    def __init__(
        self,
        vault: CredentialVault,
        *,
        model_id: str = "gpt-6-luna",
        client_eligible: bool = True,
    ) -> None:
        self._vault = vault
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
        """Query OpenAI for models accessible to the signed-in token, with fallback."""
        token = self._load_access_token()
        if not token or importlib.util.find_spec("openai") is None:
            return list(self.AVAILABLE_MODELS)
        try:
            from openai import OpenAI  # lazy import

            client = OpenAI(api_key=token)
            resp = client.models.list()
            ids = [
                str(m.id)
                for m in getattr(resp, "data", [])
                if getattr(m, "id", None)
            ]
            if ids:
                gpt_ids = sorted((m for m in ids if m.startswith("gpt-")), reverse=True)
                other_ids = sorted(m for m in ids if not m.startswith("gpt-"))
                return gpt_ids + other_ids
        except Exception:
            pass
        return list(self.AVAILABLE_MODELS)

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

    def _post_token_request(
        self, params: dict[str, str]
    ) -> tuple[dict[str, object] | None, str]:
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
                err_body = json.loads(exc.read().decode("utf-8"))
                if isinstance(err_body, dict):
                    err_code = err_body.get("error") or err_body.get("code")
                    err_desc = err_body.get("error_description") or err_body.get("message")
                    if err_code:
                        detail = f"{detail}:{err_code}"
                    if isinstance(err_desc, str) and err_desc:
                        detail = f"{detail} ({err_desc})"
            except Exception:
                pass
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
                        "Check SHRI for connection status; you may close this tab.</h3></body></html>"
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
            return False, f"oauth_denied:{result_box['error']}"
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

    @staticmethod
    def _format_api_failure(exc: Exception) -> tuple[ErrorCode, str]:
        """Classify an OpenAI SDK exception and return a sanitized user-facing error message."""
        raw_msg = str(exc)
        lower = raw_msg.lower()
        code = (
            ErrorCode.QUOTA_EXCEEDED
            if "quota" in lower or "429" in lower
            else ErrorCode.PROVIDER_UNAVAILABLE
        )
        status = getattr(exc, "status_code", None)
        status_part = f" HTTP {status}" if isinstance(status, int) else ""
        body = getattr(exc, "body", None)
        body_text = ""
        if isinstance(body, dict):
            body_text = json.dumps(body, ensure_ascii=False)
        elif isinstance(body, str):
            body_text = body
        detail = " ".join(raw_msg.split())
        if body_text and body_text not in detail:
            detail = f"{detail} | {body_text}" if detail else body_text
        detail = detail[:280]
        suffix = (
            f": {type(exc).__name__}{status_part} - {detail}"
            if detail
            else f": {type(exc).__name__}{status_part}"
        )
        return code, f"ChatGPT plan error ({code}){suffix}"

    def _create_response(self, token: str | None, prompt: str) -> str:
        """Call OpenAI Responses API, falling back across ChatGPT-account models if needed."""
        from openai import OpenAI  # lazy import

        client = OpenAI(api_key=token)
        candidates = [self._model_id] + [m for m in self._FALLBACK_MODELS if m != self._model_id]
        last_exc: Exception | None = None
        for idx, model_id in enumerate(candidates):
            try:
                resp = client.responses.create(model=model_id, input=prompt)
                self._model_id = model_id
                return resp.output_text or ""
            except Exception as exc:
                last_exc = exc
                msg = str(exc).lower()
                is_unsupported_model = "not supported when using codex with a chatgpt account" in msg
                if not is_unsupported_model or idx == len(candidates) - 1:
                    raise
        assert last_exc is not None
        raise last_exc

    async def stream_reply(self, request: ProviderRequest) -> AsyncIterator[ProviderEvent]:
        if request.cancellation.is_cancelled:
            yield ProviderFailedEvent(
                request_id=request.request_id,
                code=ErrorCode.CANCELLED,
                message="Request cancelled.",
            )
            return
        ok, reason = await self.health()
        if not ok:
            yield ProviderFailedEvent(
                request_id=request.request_id,
                code=ErrorCode.PERMISSION_DENIED,
                message=f"ChatGPT plan unavailable ({reason}).",
            )
            return

        token = self._load_access_token()
        try:
            text = self._create_response(token, request.context_text)
        except Exception as exc:
            msg = str(exc).lower()
            is_auth_error = any(
                marker in msg for marker in ("401", "unauthorized", "invalid_api_key", "expired")
            )
            if is_auth_error and self._refresh_access_token():
                try:
                    text = self._create_response(self._load_access_token(), request.context_text)
                except Exception as retry_exc:
                    code, err_msg = self._format_api_failure(retry_exc)
                    yield ProviderFailedEvent(
                        request_id=request.request_id,
                        code=code,
                        message=err_msg,
                    )
                    return
            else:
                code, err_msg = self._format_api_failure(exc)
                yield ProviderFailedEvent(
                    request_id=request.request_id,
                    code=code,
                    message=err_msg,
                )
                return

        yield TextDeltaEvent(request_id=request.request_id, delta=text)
        yield ProviderCompletedEvent(request_id=request.request_id, full_text=text)

    async def cancel(self, request_id: str) -> None:
        return None

    async def close(self) -> None:
        return None
