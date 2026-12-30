"""Windows Credential Manager vault wrapper via keyring."""

from __future__ import annotations

import json

import keyring
import keyring.errors
from keyring.backend import KeyringBackend

# Windows CredWriteW enforces CRED_MAX_CREDENTIAL_BLOB_SIZE = 2560 bytes (UTF-16LE).
# 900 chars (~1800 bytes UTF-16LE) stays safely below that limit.
_MAX_CHARS_PER_BLOB = 900
_CHUNK_MANIFEST_KEY = "__shri_chunks"


class CredentialVaultError(RuntimeError):
    """Raised when the credential backend is unavailable or invalid."""


class CredentialVault:
    """Stores and retrieves secrets using a validated keyring backend."""

    def __init__(self, service_name: str = "SHRI.DesktopAssistant") -> None:
        self._service_name = service_name

    @property
    def service_name(self) -> str:
        return self._service_name

    def backend_info(self) -> tuple[bool, str]:
        """Return (is_valid, backend_name) without touching any secrets."""
        try:
            backend: KeyringBackend = keyring.get_keyring()
        except Exception as exc:  # pragma: no cover - defensive
            return False, f"error:{type(exc).__name__}"

        name = f"{type(backend).__module__}.{type(backend).__name__}"
        if "fail" in name.lower() or "null" in name.lower():
            return False, name
        return True, name

    def _require_valid_backend(self) -> None:
        ok, name = self.backend_info()
        if not ok:
            raise CredentialVaultError(f"Unsupported or unavailable keyring backend: {name}")

    @staticmethod
    def _parse_chunk_count(raw: str | None) -> int | None:
        if not raw or not raw.startswith("{"):
            return None
        try:
            parsed = json.loads(raw)
        except ValueError:
            return None
        if isinstance(parsed, dict):
            count = parsed.get(_CHUNK_MANIFEST_KEY)
            if isinstance(count, int) and count > 0:
                return count
        return None

    def _delete_chunk_range(self, key: str, start: int, end: int) -> None:
        for idx in range(start, end):
            try:
                keyring.delete_password(self._service_name, f"{key}__chunk_{idx}")
            except keyring.errors.PasswordDeleteError:
                pass

    def set_secret(self, key: str, value: str) -> None:
        """Store a non-empty secret in the OS credential vault, chunking if large."""
        if not key or not value:
            raise ValueError("Credential key and value must be non-empty")
        self._require_valid_backend()
        old_count = self._parse_chunk_count(keyring.get_password(self._service_name, key))

        if len(value) <= _MAX_CHARS_PER_BLOB:
            keyring.set_password(self._service_name, key, value)
            if old_count:
                self._delete_chunk_range(key, 0, old_count)
            return

        chunks = [
            value[i : i + _MAX_CHARS_PER_BLOB]
            for i in range(0, len(value), _MAX_CHARS_PER_BLOB)
        ]
        for idx, chunk in enumerate(chunks):
            keyring.set_password(self._service_name, f"{key}__chunk_{idx}", chunk)
        keyring.set_password(
            self._service_name,
            key,
            json.dumps({_CHUNK_MANIFEST_KEY: len(chunks)}),
        )
        if old_count and old_count > len(chunks):
            self._delete_chunk_range(key, len(chunks), old_count)

    def get_secret(self, key: str) -> str | None:
        """Retrieve a secret from the OS credential vault."""
        if not key:
            raise ValueError("Credential key must be non-empty")
        self._require_valid_backend()
        raw = keyring.get_password(self._service_name, key)
        count = self._parse_chunk_count(raw)
        if count is None:
            return raw
        parts: list[str] = []
        for idx in range(count):
            part = keyring.get_password(self._service_name, f"{key}__chunk_{idx}")
            if part is None:
                return None
            parts.append(part)
        return "".join(parts)

    def delete_secret(self, key: str) -> None:
        """Delete a secret (and any chunks) if present."""
        if not key:
            raise ValueError("Credential key must be non-empty")
        self._require_valid_backend()
        count = self._parse_chunk_count(keyring.get_password(self._service_name, key))
        if count:
            self._delete_chunk_range(key, 0, count)
        try:
            keyring.delete_password(self._service_name, key)
        except keyring.errors.PasswordDeleteError:
            return
