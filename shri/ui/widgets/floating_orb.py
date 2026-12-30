"""Optional draggable floating widget sharing the active SHRI session."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QMouseEvent, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QWidget

from shri.ui.styles.tokens import BG_SURFACE

THEME_ACCENTS: dict[str, str] = {
    "digital-soul": "#B88CFF",
    "neural-orb": "#22E7FF",
    "living-universe": "#48F3C1",
}


class FloatingOrb(QWidget):
    """Compact floating pill sharing the main SHRI session (no second WebGL renderer)."""

    def __init__(
        self,
        on_activate: Callable[[], None],
        *,
        on_toggle_mute: Callable[[], None] | None = None,
        on_stop_all: Callable[[], None] | None = None,
        theme_id: str = "digital-soul",
        always_on_top: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._on_activate = on_activate
        self._on_toggle_mute = on_toggle_mute
        self._on_stop_all = on_stop_all
        self._accent = THEME_ACCENTS.get(theme_id, "#B88CFF")
        self._mic_muted = True
        self._drag_offset: QPoint | None = None
        self.setFixedSize(164, 46)
        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool
        if always_on_top:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setToolTip("SHRI Mini Control (drag to move, double-click to open)")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 6, 10, 6)
        layout.setSpacing(6)

        self._show_btn = QPushButton("SHRI")
        self._show_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._show_btn.setToolTip("Show SHRI window")
        self._show_btn.clicked.connect(self._on_activate)

        self._mic_btn = QPushButton("Mute")
        self._mic_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._mic_btn.setToolTip("Toggle microphone")
        if self._on_toggle_mute is not None:
            self._mic_btn.clicked.connect(self._on_toggle_mute)

        self._stop_btn = QPushButton("■")
        self._stop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._stop_btn.setToolTip("Stop all")
        if self._on_stop_all is not None:
            self._stop_btn.clicked.connect(self._on_stop_all)

        btn_style = (
            "QPushButton { background: rgba(255,255,255,0.07); color: #F2F5F9; "
            "border: 1px solid rgba(255,255,255,0.14); border-radius: 11px; "
            "padding: 3px 8px; font-size: 11px; font-weight: 600; }"
            "QPushButton:hover { background: rgba(255,255,255,0.16); }"
        )
        for btn in (self._show_btn, self._mic_btn, self._stop_btn):
            btn.setStyleSheet(btn_style)
            layout.addWidget(btn)

    def update_state(self, *, theme_id: str, mic_muted: bool) -> None:
        self._accent = THEME_ACCENTS.get(theme_id, "#B88CFF")
        self._mic_muted = mic_muted
        self._mic_btn.setText("Muted" if mic_muted else "Live")
        self.update()

    def paintEvent(self, _event: object) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        bg = QColor(BG_SURFACE)
        bg.setAlpha(235)
        painter.setBrush(bg)
        painter.setPen(QPen(QColor(self._accent), 1.5))
        painter.drawRoundedRect(2, 2, self.width() - 4, self.height() - 4, 21, 21)
        painter.end()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_offset)

    def mouseReleaseEvent(self, _event: QMouseEvent) -> None:
        self._drag_offset = None

    def mouseDoubleClickEvent(self, _event: QMouseEvent) -> None:
        self._on_activate()
