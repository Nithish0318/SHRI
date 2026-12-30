"""Windows Credential Manager vault wrapper via keyring."""

from __future__ import annotations

import keyring
from keyring.backend import KeyringBackend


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

    def set_secret(self, key: str, value: str) -> None:
        """Store a non-empty secret in the OS credential vault."""
        if not key or not value:
            raise ValueError("Credential key and value must be non-empty")
        self._require_valid_backend()
        keyring.set_password(self._service_name, key, value)

    def get_secret(self, key: str) -> str | None:
        """Retrieve a secret from the OS credential vault."""
        if not key:
            raise ValueError("Credential key must be non-empty")
        self._require_valid_backend()
        return keyring.get_password(self._service_name, key)

    def delete_secret(self, key: str) -> None:
        """Delete a secret if present."""
        if not key:
            raise ValueError("Credential key must be non-empty")
        self._require_valid_backend()
        try:
            keyring.delete_password(self._service_name, key)
        except keyring.errors.PasswordDeleteError:
            return
