"""Reusable risk-aware action approval dialog."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from shri.security.approvals import ApprovalTicket
from shri.security.policy import PermissionDecision


class PermissionDialog(QDialog):
    """Modal confirmation dialog bound to a single ApprovalTicket."""

    def __init__(self, ticket: ApprovalTicket, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.decision: PermissionDecision = PermissionDecision.DENY
        self.setWindowTitle("SHRI Action Approval")
        self.setMinimumWidth(440)

        layout = QVBoxLayout(self)

        is_high = ticket.risk_level == "high_risk"
        risk_badge = QLabel(
            "HIGH RISK — ALWAYS CONFIRM" if is_high else "MEDIUM RISK — CONFIGURABLE"
        )
        risk_badge.setStyleSheet(
            "font-weight: 700; font-size: 11px; color: #F87171;"
            if is_high
            else "font-weight: 700; font-size: 11px; color: #FBBF24;"
        )
        layout.addWidget(risk_badge)

        title = QLabel(f"Approve action: {ticket.tool_id}")
        title.setStyleSheet("font-weight: 600; font-size: 14px;")
        layout.addWidget(title)

        preview = QLabel(ticket.preview_text)
        preview.setWordWrap(True)
        layout.addWidget(preview)

        scope_line = (
            f"Scope: {ticket.scope_key or ticket.tool_id} | "
            f"Source: {ticket.source} | Target: {ticket.target}"
        )
        meta = QLabel(scope_line)
        meta.setStyleSheet("color: #8B949E; font-size: 11px;")
        meta.setWordWrap(True)
        layout.addWidget(meta)

        btn_row = QHBoxLayout()
        deny_btn = QPushButton("Deny")
        deny_btn.clicked.connect(lambda: self._choose(PermissionDecision.DENY, accept=False))
        btn_row.addWidget(deny_btn)
        btn_row.addStretch()

        allowed = set(ticket.allowed_decisions)
        if not is_high and PermissionDecision.ALLOW_ALWAYS_SCOPE.value in allowed:
            always_btn = QPushButton("Always allow for this scope")
            always_btn.clicked.connect(
                lambda: self._choose(PermissionDecision.ALLOW_ALWAYS_SCOPE, accept=True)
            )
            btn_row.addWidget(always_btn)

        if not is_high and PermissionDecision.ALLOW_SESSION.value in allowed:
            session_btn = QPushButton("Allow for this session")
            session_btn.clicked.connect(
                lambda: self._choose(PermissionDecision.ALLOW_SESSION, accept=True)
            )
            btn_row.addWidget(session_btn)

        once_btn = QPushButton("Allow once")
        once_btn.setObjectName("primaryBtn")
        once_btn.clicked.connect(lambda: self._choose(PermissionDecision.ALLOW_ONCE, accept=True))
        btn_row.addWidget(once_btn)

        layout.addLayout(btn_row)

    def _choose(self, decision: PermissionDecision, *, accept: bool) -> None:
        self.decision = decision
        if accept:
            self.accept()
        else:
            self.reject()


class ApprovalWindow(QMainWindow):
    """Marshal worker requests to the UI thread, preserving denial and grant scope."""

    _approval_requested = Signal(object, object, object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._force_quit = False
        self._approval_requested.connect(self._on_worker_approval_requested)

    def _approve_ticket(self, ticket: ApprovalTicket) -> PermissionDecision:
        return PermissionDecision.DENY

    def _on_worker_approval_requested(
        self, ticket: ApprovalTicket, done_event: object, result_box: list[PermissionDecision]
    ) -> None:
        import threading

        assert isinstance(done_event, threading.Event)
        try:
            result_box.append(self._approve_ticket(ticket))
        except Exception:
            result_box.append(PermissionDecision.DENY)
        finally:
            done_event.set()

    def approve_ticket_from_worker(self, ticket: ApprovalTicket) -> PermissionDecision:
        """Thread-safe approval prompt for background voice commands."""
        import threading

        done_event = threading.Event()
        result_box: list[PermissionDecision] = []
        self._approval_requested.emit(ticket, done_event, result_box)
        for _ in range(1200):
            if self._force_quit:
                break
            if done_event.wait(timeout=0.1):
                return result_box[0] if result_box else PermissionDecision.DENY
        return PermissionDecision.DENY
