"""Optional draggable floating orb widget with low-motion cyan indicator."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QMouseEvent, QPainter
from PySide6.QtWidgets import QWidget

from shri.ui.styles.tokens import ACCENT_CYAN, BG_SURFACE


class FloatingOrb(QWidget):
    """Compact always-on-top draggable orb for quick restore/stop."""

    def __init__(self, on_activate: Callable[[], None], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._on_activate = on_activate
        self._drag_offset: QPoint | None = None
        self.setFixedSize(48, 48)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setToolTip("SHRI Orb (click to open)")

    def paintEvent(self, _event: object) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(QColor(BG_SURFACE))
        painter.setPen(QColor(ACCENT_CYAN))
        painter.drawEllipse(4, 4, 40, 40)
        painter.setBrush(QColor(ACCENT_CYAN))
        painter.drawEllipse(16, 16, 16, 16)
        painter.end()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_offset)

    def mouseDoubleClickEvent(self, _event: QMouseEvent) -> None:
        self._on_activate()
