"""Reusable ProviderSelector widget displaying capability badges."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QWidget

from shri.core.models import ProviderCapability


class ProviderSelector(QWidget):
    """Selects an intelligence provider and model, and displays capability badges."""

    model_changed = Signal(str, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._capabilities: dict[str, ProviderCapability] = {}
        self._models_by_provider: dict[str, list[str]] = {}
        self._selected_models: dict[str, str] = {}
        self._updating_models = False
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self._combo = QComboBox()
        self._combo.currentTextChanged.connect(self._on_provider_changed)

        self._model_combo = QComboBox()
        self._model_combo.currentTextChanged.connect(self._on_model_changed)

        self._badge = QLabel("local | free")
        self._badge.setStyleSheet("color: #8B949E; font-size: 11px;")

        layout.addWidget(QLabel("Provider:"))
        layout.addWidget(self._combo)
        layout.addWidget(QLabel("Model:"))
        layout.addWidget(self._model_combo)
        layout.addWidget(self._badge)

    def set_providers(
        self,
        capabilities: list[ProviderCapability],
        selected_id: str | None = None,
        models_by_provider: dict[str, list[str]] | None = None,
        selected_models: dict[str, str] | None = None,
    ) -> None:
        self._capabilities = {c.provider_id: c for c in capabilities}
        if models_by_provider is not None:
            self._models_by_provider = {k: list(v) for k, v in models_by_provider.items()}
        if selected_models is not None:
            self._selected_models = dict(selected_models)

        self._combo.blockSignals(True)
        self._combo.clear()
        for cap in capabilities:
            self._combo.addItem(cap.provider_id)
        if selected_id and selected_id in self._capabilities:
            self._combo.setCurrentText(selected_id)
        self._combo.blockSignals(False)

        active = self._combo.currentText()
        if active:
            self._on_provider_changed(active)

    def current_provider_id(self) -> str:
        return self._combo.currentText()

    def current_model_id(self) -> str:
        return self._model_combo.currentText()

    def _on_provider_changed(self, provider_id: str) -> None:
        self._update_badge(provider_id)
        self._refresh_models(provider_id)

    def _refresh_models(self, provider_id: str) -> None:
        models = self._models_by_provider.get(provider_id, [])
        self._updating_models = True
        self._model_combo.clear()
        if models:
            self._model_combo.addItems(models)
            chosen = self._selected_models.get(provider_id)
            if chosen and chosen in models:
                self._model_combo.setCurrentText(chosen)
            is_local = provider_id == "local_commands"
            self._model_combo.setEditable(not is_local)
            self._model_combo.setEnabled(len(models) > 1 or not is_local)
        else:
            self._model_combo.setEditable(False)
            self._model_combo.addItem("default")
            self._model_combo.setEnabled(False)
        self._updating_models = False

    def _on_model_changed(self, model_id: str) -> None:
        if self._updating_models or not model_id:
            return
        provider_id = self.current_provider_id()
        if provider_id:
            self._selected_models[provider_id] = model_id
            self.model_changed.emit(provider_id, model_id)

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
