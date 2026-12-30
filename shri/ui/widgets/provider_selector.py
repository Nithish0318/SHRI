"""Reusable ProviderSelector widget displaying capability badges."""

from __future__ import annotations

from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QWidget

from shri.core.models import ProviderCapability


class ProviderSelector(QWidget):
    """Selects an intelligence provider and displays its billing/capability badges."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._capabilities: dict[str, ProviderCapability] = {}
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self._combo = QComboBox()
        self._combo.currentTextChanged.connect(self._update_badge)
        self._badge = QLabel("local | free")
        self._badge.setStyleSheet("color: #8B949E; font-size: 11px;")

        layout.addWidget(QLabel("Provider:"))
        layout.addWidget(self._combo)
        layout.addWidget(self._badge)

    def set_providers(self, capabilities: list[ProviderCapability]) -> None:
        self._capabilities = {c.provider_id: c for c in capabilities}
        self._combo.clear()
        for cap in capabilities:
            self._combo.addItem(cap.provider_id)
        if capabilities:
            self._update_badge(capabilities[0].provider_id)

    def current_provider_id(self) -> str:
        return self._combo.currentText()

    def _update_badge(self, provider_id: str) -> None:
        cap = self._capabilities.get(provider_id)
        if cap is None:
            self._badge.setText("")
            return
        flags = ["offline" if cap.offline else "cloud", cap.billing_type]
        if cap.image:
            flags.append("image")
        if cap.tools:
            flags.append("tools")
        self._badge.setText(" | ".join(flags))
