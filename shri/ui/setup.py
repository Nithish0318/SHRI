"""First launch and ongoing access management, native credential entry."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from shri.bootstrap import AppContext
from shri.security.access import LABELS, MODES


def configure_access(ctx: AppContext) -> None:
    manager = ctx.permission_manager
    access = manager.access
    dialog = QDialog()
    dialog.setWindowTitle("SHRI • Permissions and models")
    layout = QVBoxLayout(dialog)
    tabs = QTabWidget()
    layout.addWidget(tabs)
    page = QWidget()
    tabs.addTab(page, "Desktop access")
    form = QVBoxLayout(page)
    form.addWidget(QLabel("Choose what SHRI can use. Change this anytime in Settings."))
    mode = QComboBox()
    mode.addItems(list(MODES))
    mode.setCurrentText(access.mode)
    form.addWidget(mode)
    form.addWidget(
        QLabel("Trusted Desktop skips routine prompts. Sensitive actions still require approval.")
    )
    boxes = {}
    for k, label in LABELS.items():
        box = QCheckBox(label)
        box.setChecked(k in access.grants)
        form.addWidget(box)
        boxes[k] = box
    roots = QListWidget()
    roots.setMaximumHeight(70)
    roots.addItems(ctx.settings.approved_folders)
    form.addWidget(roots)

    def add() -> None:
        path = QFileDialog.getExistingDirectory(dialog, "Approve folder")
        if path:
            roots.addItem(path)

    def reset() -> None:
        for item in boxes.values():
            item.setChecked(False)
        mode.setCurrentIndex(0)
        roots.clear()

    for text, fn in [
        ("Add folder", add),
        ("Remove selected folder", lambda: roots.takeItem(roots.currentRow())),
        ("Reset permissions", reset),
    ]:
        btn = QPushButton(text)
        btn.clicked.connect(fn)
        form.addWidget(btn)
    model = ctx.custom_provider
    page2 = QWidget()
    tabs.addTab(page2, "Custom model")
    from shri.ui.vision import review_tab

    if access.configured:
        tabs.addTab(review_tab(ctx), "Screen review")
    fields = QFormLayout(page2)
    fields.addRow(
        QLabel(
            "Save Base URL and model ID in Studio first. Tests use synthetic data and "
            "may incur charges."
        )
    )
    endpoint = QLineEdit(model.base_url)
    endpoint.setReadOnly(True)
    fields.addRow("Base URL", endpoint)
    fields.addRow("Model", QLineEdit(model.model_id, readOnly=True))
    name = QLineEdit(model.display_name)
    fields.addRow("Display name", name)
    protocol = QComboBox()
    protocol.addItems(["Chat Completions", "Responses"])
    protocol.setCurrentText(model.protocol)
    fields.addRow("Protocol", protocol)
    key = QLineEdit()
    key.setEchoMode(QLineEdit.EchoMode.Password)
    fields.addRow("New endpoint key (optional)", key)
    reuse = QCheckBox("Bind my previous unscoped key to this endpoint and use it for testing")
    fields.addRow(reuse)
    status = QLabel(", ".join(sorted(model.verified)) or "Capabilities unverified")
    test = QPushButton("Save model options and test connection")
    fields.addRow(test)
    fields.addRow(status)
    save = QPushButton("Allow selected permissions and continue")
    save.clicked.connect(dialog.accept)
    layout.addWidget(save)

    def check() -> None:
        if not model.model_id or not model.base_url:
            status.setText("Save a URL and model in Studio first.")
            return
        model.protocol = protocol.currentText()
        model.display_name = name.text().strip() or "Custom"
        try:
            if key.text().strip():
                ctx.vault.set_secret(model.key_name(model.endpoint), key.text().strip())
                key.clear()
            elif reuse.isChecked():
                legacy = ctx.vault.get_secret("custom_api_key")
                if not legacy:
                    status.setText("No legacy key found.")
                    return
                ctx.vault.set_secret(model.key_name(model.endpoint), legacy)
                reuse.setChecked(False)
            model.save_profile()
        except Exception:
            status.setText("Could not save credentials or configuration.")
            return
        test.setEnabled(False)
        status.setText("Checking capabilities…")
        pool = ThreadPoolExecutor(1)
        result = pool.submit(model.check_connection)
        timer = QTimer(dialog)

        def poll() -> None:
            if not result.done():
                return
            timer.stop()
            pool.shutdown(wait=False)
            test.setEnabled(True)
            status.setText(
                "Connection failed"
                if result.exception() or not result.result()
                else "Verified • " + ", ".join(sorted(result.result()))
            )

        timer.timeout.connect(poll)
        timer.start(120)

    test.clicked.connect(check)
    if not dialog.exec():
        if access.configured:
            return
        access.save("Standard", set())
    else:
        folders = [roots.item(i).text() for i in range(roots.count())]
        ctx.settings = ctx.settings.model_copy(update={"approved_folders": folders})
        ctx.settings_store.save(ctx.settings)
        access.save(mode.currentText(), {k for k, v in boxes.items() if v.isChecked()})
    manager.revoke_all_approvals()
    if not access.has("mic"):
        ctx.voice_service.stop_listening()
    if not access.has("screen"):
        ctx.controller.update_permissions(monitoring_mode="off")
