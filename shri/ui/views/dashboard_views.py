"""Modular dashboard tab views (Memory, Tasks, Usage, Privacy Settings)."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class MemoryView(QWidget):
    """Displays approved facts with refresh/clear controls (no SQL inside widget)."""

    def __init__(self, on_refresh: Callable[[], list[str]], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._on_refresh = on_refresh
        layout = QVBoxLayout(self)
        self._list = QListWidget()
        refresh_btn = QPushButton("Refresh Approved Memories")
        refresh_btn.clicked.connect(self.reload)
        layout.addWidget(QLabel("Approved Long-Term Facts (Explicitly Saved Only)"))
        layout.addWidget(self._list, stretch=1)
        layout.addWidget(refresh_btn)

    def reload(self) -> None:
        self._list.clear()
        self._list.addItems(self._on_refresh())


class UsageView(QWidget):
    """Displays estimated provider usage and budget status."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        self._summary = QLabel("Local-only mode: $0.0000 estimated spend.")
        self._summary.setWordWrap(True)
        layout.addWidget(QLabel("Usage & Local Budget Guardrails"))
        layout.addWidget(self._summary)
        layout.addStretch()

    def set_summary(self, text: str) -> None:
        self._summary.setText(text)


class PrivacySettingsView(QWidget):
    """Explicit revocable toggles for mic, screen, cloud APIs, and ChatGPT OAuth."""

    def __init__(
        self,
        *,
        on_toggle_mic: Callable[[bool], None],
        on_pause_screen: Callable[[], None],
        on_toggle_reduced_motion: Callable[[bool], None],
        on_toggle_paid_api: Callable[[bool], None] | None = None,
        on_save_api_key: Callable[[str, str], str] | None = None,
        on_chatgpt_signin: Callable[[], str] | None = None,
        on_chatgpt_disconnect: Callable[[], str] | None = None,
        paid_api_enabled: bool = False,
        initial_oauth_status: str = "Not connected",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)

        self._mic_check = QCheckBox("Mute Microphone (Recommended on startup)")
        self._mic_check.setChecked(True)
        self._mic_check.toggled.connect(on_toggle_mic)

        self._motion_check = QCheckBox("Reduced Motion")
        self._motion_check.setChecked(True)
        self._motion_check.toggled.connect(on_toggle_reduced_motion)

        self._paid_check = QCheckBox("Enable Paid APIs (Gemini / OpenAI API Key)")
        self._paid_check.setChecked(paid_api_enabled)
        if on_toggle_paid_api is not None:
            self._paid_check.toggled.connect(on_toggle_paid_api)

        pause_row = QHBoxLayout()
        pause_btn = QPushButton("Pause Screen Monitoring (Set Off)")
        pause_btn.clicked.connect(on_pause_screen)
        pause_row.addWidget(pause_btn)
        pause_row.addStretch()

        layout.addWidget(QLabel("Privacy & Accessibility Controls"))
        layout.addWidget(self._mic_check)
        layout.addWidget(self._motion_check)
        layout.addWidget(self._paid_check)
        layout.addLayout(pause_row)

        # ChatGPT Plus/Pro OAuth (Sign in with ChatGPT)
        layout.addWidget(QLabel("ChatGPT Plan (OAuth PKCE)"))
        oauth_row = QHBoxLayout()
        self._oauth_status = QLabel(initial_oauth_status)
        signin_btn = QPushButton("Sign in with ChatGPT")
        signin_btn.setObjectName("primaryBtn")
        disconnect_btn = QPushButton("Disconnect")

        def _do_signin() -> None:
            if on_chatgpt_signin is not None:
                self._oauth_status.setText(on_chatgpt_signin())

        def _do_disconnect() -> None:
            if on_chatgpt_disconnect is not None:
                self._oauth_status.setText(on_chatgpt_disconnect())

        signin_btn.clicked.connect(_do_signin)
        disconnect_btn.clicked.connect(_do_disconnect)
        oauth_row.addWidget(signin_btn)
        oauth_row.addWidget(disconnect_btn)
        oauth_row.addWidget(self._oauth_status, stretch=1)
        layout.addLayout(oauth_row)

        # API Key Vault Storage (Windows Credential Manager)
        layout.addWidget(QLabel("API Keys (Stored in Windows Credential Manager)"))
        self._key_status = QLabel("")
        for label_text, secret_name in (
            ("Gemini API Key:", "gemini_api_key"),
            ("OpenAI API Key:", "openai_api_key"),
            ("Custom Model API Key:", "custom_api_key"),
        ):
            row = QHBoxLayout()
            inp = QLineEdit()
            inp.setEchoMode(QLineEdit.EchoMode.Password)
            inp.setPlaceholderText(f"Paste {label_text.rstrip(':')}")
            save_btn = QPushButton("Save")

            def _make_saver(name: str, field: QLineEdit) -> Callable[[], None]:
                def _save() -> None:
                    if on_save_api_key is not None and field.text().strip():
                        msg = on_save_api_key(name, field.text().strip())
                        field.clear()
                        self._key_status.setText(msg)

                return _save

            save_btn.clicked.connect(_make_saver(secret_name, inp))
            row.addWidget(QLabel(label_text))
            row.addWidget(inp, stretch=1)
            row.addWidget(save_btn)
            layout.addLayout(row)

        layout.addWidget(self._key_status)
        layout.addStretch()
