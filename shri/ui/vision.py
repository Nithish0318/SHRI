"""A user-initiated, single-frame review. No persistence or unattended uploads."""

from __future__ import annotations

import asyncio
import uuid
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QBuffer, QIODevice, Qt, QTimer
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from shri.bootstrap import AppContext
from shri.core.models import RequestOrigin, UserRequest
from shri.security.approvals import ApprovalTicket


def review_tab(ctx: AppContext) -> QWidget:
    widget = QWidget()
    layout = QVBoxLayout(widget)
    layout.addWidget(
        QLabel("One frame only. Move the pointer to the desired display within 3 seconds.")
    )
    choice = QComboBox()
    for pid in ctx.provider_registry.list_ids():
        provider = ctx.provider_registry.get(pid)
        if provider.capabilities.image:
            label = pid
            if pid == "custom":
                label = ctx.custom_provider.display_name + " • " + ctx.custom_provider.endpoint
            choice.addItem(label, pid)
    layout.addWidget(choice)
    capture = QPushButton("Capture display in 3 seconds")
    layout.addWidget(capture)
    preview = QLabel("Enable local screen access and save before capturing.")
    layout.addWidget(preview)
    question = QLineEdit("Explain this screen.")
    layout.addWidget(question)
    send = QPushButton("Send this image and question once to the selected provider")
    layout.addWidget(send)
    send.setEnabled(False)
    answer = QPlainTextEdit()
    answer.setReadOnly(True)
    layout.addWidget(answer)
    access = ctx.permission_manager.access
    frame = b""

    def taken() -> None:
        nonlocal frame
        capture.setEnabled(True)
        screen = QApplication.screenAt(QCursor.pos())
        if screen is None or not access.has("screen"):
            return
        pix = screen.grabWindow(0)
        if pix.isNull():
            answer.setPlainText("Capture unavailable.")
            return
        data = QBuffer()
        data.open(QIODevice.OpenModeFlag.WriteOnly)
        if not pix.save(data, "PNG"):
            return
        frame = bytes(data.data().data())
        preview.setPixmap(pix.scaled(610, 310, Qt.AspectRatioMode.KeepAspectRatio))
        send.setEnabled(choice.count() > 0)

    countdown = QTimer(widget)
    countdown.setSingleShot(True)
    countdown.timeout.connect(taken)

    def begin() -> None:
        if not access.has("screen"):
            return
        send.setEnabled(False)
        capture.setEnabled(False)
        preview.setText("Capturing in 3 seconds…")
        countdown.start(3000)

    def submit() -> None:
        nonlocal frame
        if not frame or not question.text().strip():
            return
        pid = str(choice.currentData())
        if pid == "custom" and not choice.currentText().endswith(
            " • " + ctx.custom_provider.endpoint
        ):
            answer.setPlainText("Destination changed. Reopen Screen review.")
            return
        if not ctx.provider_registry.get(pid).capabilities.offline and not access.has("vision"):
            answer.setPlainText("Enable cloud vision and save first.")
            return
        token = ctx.controller.new_request_token()
        req = UserRequest(
            uuid.uuid4().hex, RequestOrigin.TYPED, question.text(), cancellation=token
        )
        image = frame
        frame = b""
        send.setEnabled(False)
        capture.setEnabled(False)
        answer.setPlainText("Waiting for the selected model…")

        # Bind the explicit send click to a single request and destination. Never approve tools.
        def consent(ticket: ApprovalTicket) -> bool:
            return (
                ticket.tool_id == "share_observation"
                and ticket.target == pid
                and not token.is_cancelled
            )

        def run() -> str:
            try:
                return asyncio.run(
                    ctx.router.route(
                        req,
                        selected_provider_id=pid,
                        paid_api_enabled=ctx.settings.paid_api_enabled,
                        approved_image=image,
                        approval_callback=consent,
                        review_only=True,
                    )
                ).reply_text
            finally:
                ctx.controller.finish_request(token)

        pool = ThreadPoolExecutor(1)
        job = pool.submit(run)
        pool.shutdown(wait=False)
        timer = QTimer(widget)
        widget.destroyed.connect(lambda: token.cancel())

        def poll() -> None:
            if job.done():
                timer.stop()
                capture.setEnabled(True)
                answer.setPlainText("Vision request failed." if job.exception() else job.result())

        timer.timeout.connect(poll)
        timer.start(120)

    capture.clicked.connect(begin)
    send.clicked.connect(submit)
    return widget
