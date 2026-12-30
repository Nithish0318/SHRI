"""Reusable one-use action approval dialog."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from shri.security.approvals import ApprovalTicket


class PermissionDialog(QDialog):
    """Modal confirmation dialog bound to a single ApprovalTicket."""

    def __init__(self, ticket: ApprovalTicket, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("SHRI Action Approval")
        self.setMinimumWidth(400)

        layout = QVBoxLayout(self)
        title = QLabel(f"Approve action: {ticket.tool_id}")
        title.setStyleSheet("font-weight: 600; font-size: 14px;")
        layout.addWidget(title)

        preview = QLabel(ticket.preview_text)
        preview.setWordWrap(True)
        layout.addWidget(preview)

        meta = QLabel(f"Source: {ticket.source} | Target: {ticket.target}")
        meta.setStyleSheet("color: #8B949E; font-size: 11px;")
        layout.addWidget(meta)

        btn_row = QHBoxLayout()
        deny_btn = QPushButton("Cancel")
        deny_btn.clicked.connect(self.reject)

        allow_btn = QPushButton("Approve")
        allow_btn.setObjectName("primaryBtn")
        allow_btn.clicked.connect(self.accept)

        btn_row.addStretch()
        btn_row.addWidget(deny_btn)
        btn_row.addWidget(allow_btn)
        layout.addLayout(btn_row)
