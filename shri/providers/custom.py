"""Custom OpenAI-compatible Chat Completions provider ("Set up your own model")."""

from __future__ import annotations

import asyncio
import hashlib
import json
import urllib.error
import urllib.request
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from urllib.parse import urlparse

from shri.config.settings import Settings, is_loopback_url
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
from shri.providers.plan_tools import chat_functions
from shri.providers.probes import adapt, image_content, parse_response, probe
from shri.security.credentials import CredentialVault, CredentialVaultError

CustomTransport = Callable[[str, dict[str, str], dict[str, object], float], tuple[str, list[str]]]


def normalize_chat_completions_url(raw_url: str) -> str:
    """Normalize a base or full endpoint URL to .../chat/completions."""
    clean = raw_url.strip().rstrip("/")
    if not clean:
        return ""
    if clean.endswith("/chat/completions"):
        return clean
    return f"{clean}/chat/completions"


def _default_transport(
    url: str,
    headers: dict[str, str],
    payload: dict[str, object],
    timeout_seconds: float,
) -> tuple[str, list[str]]:
    """Execute HTTP POST and return (content_type, lines)."""
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args: object, **kwargs: object) -> None:
            return None

    opener = urllib.request.build_opener(NoRedirect())
    with opener.open(req, timeout=timeout_seconds) as resp:
        content_type = str(resp.headers.get("Content-Type", "")).lower()
        lines: list[str] = []
        if "text/event-stream" in content_type:
            for raw_line in resp:
                lines.append(raw_line.decode("utf-8", errors="replace").rstrip("\r\n"))
        else:
            raw_bytes: bytes = resp.read()
            lines.append(raw_bytes.decode("utf-8", errors="replace"))
        return content_type, lines


class CustomOpenAiProvider:
    """OpenAI-compatible Chat Completions adapter with user-configured URL, model, and
    optional key."""

    SECRET_KEY = "custom_api_key"

    def __init__(
        self,
        vault: CredentialVault,
        *,
        base_url: str = "",
        model_name: str = "",
        paid_api_enabled: bool = False,
        transport: CustomTransport | None = None,
        timeout_seconds: float = 30.0,
        profile: Path | None = None,
    ) -> None:
        self._vault = vault
        self._base_url = base_url.strip()
        self._model_id = model_name.strip()
        self._paid_api_enabled = paid_api_enabled
        self._transport = transport or _default_transport
        self._timeout_seconds = timeout_seconds
        self.profile = profile
        self.protocol = "Chat Completions"
        self.display_name = "Custom"
        self._checks: dict[str, list[str]] = {}
        if profile and profile.exists():
            try:
                data = json.loads(profile.read_text(encoding="utf8"))
                if data["protocol"] in ("Chat Completions", "Responses"):
                    self.protocol = data["protocol"]
                    self.display_name = str(data["name"])
                    self._checks = data["checks"] if isinstance(data["checks"], dict) else {}
            except (ValueError, OSError, KeyError, TypeError):
                pass

    def save_profile(self) -> None:
        if self.profile:
            self.profile.write_text(
                json.dumps(
                    dict(protocol=self.protocol, name=self.display_name, checks=self._checks)
                ),
                encoding="utf8",
            )

    @property
    def endpoint(self) -> str:
        base = (
            Settings.validate_custom_model_url(self._base_url)
            .rstrip("/")
            .removesuffix("/chat/completions")
            .removesuffix("/responses")
        )
        if not base:
            raise ValueError("Set a Base URL first")
        return base + ("/responses" if self.protocol == "Responses" else "/chat/completions")

    @staticmethod
    def key_name(endpoint: str) -> str:
        return "custom_" + hashlib.sha256(endpoint.encode()).hexdigest()

    @property
    def identity(self) -> str:
        return self.key_name(self.endpoint) + "|" + self.model_id

    @property
    def verified(self) -> set[str]:
        try:
            return set(self._checks.get(self.identity, []))
        except (ValueError, TypeError):
            return set()

    def check_connection(self) -> set[str]:
        endpoint = self.endpoint
        identity = self.identity
        headers = {"Content-Type": "application/json"}
        key = self._vault.get_secret(self.key_name(endpoint))
        if key:
            headers["Authorization"] = "Bearer " + key
        checks = probe(
            self.model_id, self.protocol, lambda data: self._transport(endpoint, headers, data, 8)
        )
        self._checks[identity] = sorted(checks)
        self.save_profile()
        return checks

    @property
    def base_url(self) -> str:
        return self._base_url

    @property
    def model_id(self) -> str:
        return self._model_id

    def configure(self, *, base_url: str | None = None, model_name: str | None = None) -> None:
        """Update endpoint URL and/or model name at runtime."""
        if base_url is not None:
            self._base_url = base_url.strip()
        if model_name is not None:
            self._model_id = model_name.strip()

    def set_model(self, model_id: str) -> None:
        if model_id.strip():
            self._model_id = model_id.strip()

    def set_paid_api_enabled(self, enabled: bool) -> None:
        self._paid_api_enabled = enabled

    async def cancel(self, request_id: str) -> None:
        """Cancellation is driven by request.cancellation token."""
        _ = request_id

    async def close(self) -> None:
        """No persistent connections held across requests."""

    @property
    def is_local_endpoint(self) -> bool:
        return is_loopback_url(self._base_url)

    @property
    def capabilities(self) -> ProviderCapability:
        local = self.is_local_endpoint
        return ProviderCapability(
            provider_id="custom",
            text=True,
            image="image" in self.verified,
            tools="tools" in self.verified,
            native_audio=False,
            offline=local,
            billing_type="free_local" if local else "custom_endpoint",
        )

    async def health(self) -> tuple[bool, str]:
        if not self._base_url:
            return False, "custom_url_missing"
        if not self._model_id:
            return False, "custom_model_missing"
        try:
            _ = self.endpoint
        except ValueError:
            return False, "invalid_custom_url"
        parsed = urlparse(self._base_url)
        scheme = parsed.scheme.lower()
        if scheme not in {"http", "https"} or not parsed.hostname:
            return False, "invalid_custom_url"
        if scheme == "http" and not self.is_local_endpoint:
            return False, "https_required_for_remote_url"
        return True, f"ready:{self._model_id}"

    async def stream_reply(self, request: ProviderRequest) -> AsyncIterator[ProviderEvent]:
        if request.cancellation.is_cancelled:
            yield ProviderFailedEvent(
                request_id=request.request_id,
                code=ErrorCode.CANCELLED,
                message="Request cancelled.",
            )
            return

        ok, detail = await self.health()
        if not ok:
            code = (
                ErrorCode.PERMISSION_DENIED
                if detail == "paid_api_disabled"
                else ErrorCode.PROVIDER_UNAVAILABLE
            )
            yield ProviderFailedEvent(
                request_id=request.request_id,
                code=code,
                message=f"Custom model unavailable ({detail}).",
            )
            return

        endpoint = self.endpoint
        protocol = self.protocol
        checked = self.verified
        if request.approved_image and "image" not in checked:
            yield ProviderFailedEvent(
                request_id=request.request_id,
                code=ErrorCode.PERMISSION_DENIED,
                message="Verify image support first.",
            )
            return
        api_key: str | None = None
        try:
            api_key = self._vault.get_secret(self.key_name(endpoint))
        except CredentialVaultError:
            api_key = None

        headers: dict[str, str] = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        messages: list[dict[str, object]] = []
        if request.allowed_tool_names and "tools" in checked:
            messages.append(
                {
                    "role": "system",
                    "content": (
                        "You are SHRI, a Windows desktop agent with keyboard and mouse tools. "
                        "When the user asks to click, filter, search, type, scroll, or operate an "
                        "already-open window or website (like Chrome, Gmail, or TallyPrime), "
                        "ALWAYS use ui_inspect -> ui_click / ui_invoke -> ui_type -> ui_key inside "
                        "that existing window. Do NOT open a new browser tab with open_browser_url "
                        "when the user wants to act on an open page. Execute one step at a time "
                        "and stop with a concise summary once the task is complete."
                    ),
                }
            )
        messages.append(
            {
                "role": "user",
                "content": image_content(request.context_text, request.approved_image)
                if request.approved_image
                else request.context_text,
            }
        )
        payload: dict[str, object] = {
            "model": self._model_id,
            "messages": messages,
            "stream": "stream" in checked,
        }
        if request.allowed_tool_names and "tools" in checked:
            payload["tools"] = chat_functions(request.allowed_tool_names)
            payload["tool_choice"] = "auto"

        try:
            content_type, lines = await asyncio.to_thread(
                self._transport, endpoint, headers, adapt(payload, protocol), self._timeout_seconds
            )
            if protocol == "Responses":
                content_type, lines = "application/json", [json.dumps(parse_response(lines))]
        except urllib.error.HTTPError as exc:
            err_code = (
                ErrorCode.QUOTA_EXCEEDED if exc.code == 429 else ErrorCode.PROVIDER_UNAVAILABLE
            )
            yield ProviderFailedEvent(
                request_id=request.request_id,
                code=err_code,
                message=f"Custom endpoint HTTP {exc.code}.",
            )
            return
        except Exception as exc:
            yield ProviderFailedEvent(
                request_id=request.request_id,
                code=ErrorCode.PROVIDER_UNAVAILABLE,
                message=f"Custom endpoint failed ({type(exc).__name__}).",
            )
            return

        if request.cancellation.is_cancelled:
            yield ProviderFailedEvent(
                request_id=request.request_id,
                code=ErrorCode.CANCELLED,
                message="Request cancelled.",
            )
            return

        chunks: list[str] = []
        tool_call_acc: dict[int, dict[str, str]] = {}
        if "text/event-stream" in content_type or any(line.startswith("data:") for line in lines):
            for line in lines:
                if not line.startswith("data:"):
                    continue
                raw_data = line[5:].strip()
                if raw_data == "[DONE]":
                    break
                try:
                    obj = json.loads(raw_data)
                except ValueError:
                    continue
                choices = obj.get("choices") or []
                if not choices:
                    continue
                delta = choices[0].get("delta") or {}
                content = delta.get("content")
                if isinstance(content, str) and content:
                    chunks.append(content)
                    yield TextDeltaEvent(request_id=request.request_id, delta=content)
                for tc in delta.get("tool_calls") or []:
                    idx = int(tc.get("index", 0))
                    entry = tool_call_acc.setdefault(idx, {"name": "", "arguments": ""})
                    fn = tc.get("function") or {}
                    if isinstance(fn.get("name"), str) and fn["name"]:
                        entry["name"] = fn["name"]
                    if isinstance(fn.get("arguments"), str):
                        entry["arguments"] += fn["arguments"]
        else:
            raw_json = "\n".join(lines).strip()
            try:
                obj = json.loads(raw_json)
                choices = obj.get("choices") or []
                if choices:
                    msg = choices[0].get("message") or {}
                    content = msg.get("content")
                    if isinstance(content, str) and content:
                        chunks.append(content)
                        yield TextDeltaEvent(request_id=request.request_id, delta=content)
                    for idx, tc in enumerate(msg.get("tool_calls") or []):
                        fn = tc.get("function") or {}
                        name = fn.get("name")
                        raw_args = fn.get("arguments", "{}")
                        if isinstance(name, str) and name:
                            tool_call_acc[idx] = {
                                "name": name,
                                "arguments": raw_args
                                if isinstance(raw_args, str)
                                else json.dumps(raw_args),
                            }
            except ValueError:
                yield ProviderFailedEvent(
                    request_id=request.request_id,
                    code=ErrorCode.PROVIDER_UNAVAILABLE,
                    message="Custom endpoint returned invalid JSON.",
                )
                return

        emitted_tools = False
        for idx in sorted(tool_call_acc):
            entry = tool_call_acc[idx]
            name = entry["name"]
            if not name or name not in request.allowed_tool_names or "tools" not in checked:
                continue
            try:
                parsed_args = json.loads(entry["arguments"] or "{}")
            except ValueError:
                continue
            if not isinstance(parsed_args, dict):
                continue
            emitted_tools = True
            yield ToolProposalEvent(
                request_id=request.request_id,
                tool_name=name,
                arguments=parsed_args,
            )

        full_text = "".join(chunks).strip()
        if not full_text and not emitted_tools:
            yield ProviderFailedEvent(
                request_id=request.request_id,
                code=ErrorCode.PROVIDER_UNAVAILABLE,
                message="Custom endpoint returned an empty response.",
            )
            return

        yield ProviderCompletedEvent(request_id=request.request_id, full_text=full_text)
