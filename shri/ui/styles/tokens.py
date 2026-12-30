"""Dark cyan design tokens for SHRI UI."""

from __future__ import annotations

BG_PRIMARY = "#0B1117"
BG_SURFACE = "#121A24"
BG_ELEVATED = "#1A2533"
ACCENT_CYAN = "#22D3EE"
ACCENT_CYAN_DIM = "#0E7490"
TEXT_PRIMARY = "#E6EDF3"
TEXT_MUTED = "#8B949E"
BORDER_SUBTLE = "#263344"
STATUS_OK = "#34D399"
STATUS_WARN = "#FBBF24"
STATUS_DANGER = "#F87171"

DARK_CYAN_QSS = f"""
QWidget {{
    background-color: {BG_PRIMARY};
    color: {TEXT_PRIMARY};
    font-family: "Segoe UI", sans-serif;
    font-size: 13px;
}}
QFrame#surfaceCard {{
    background-color: {BG_SURFACE};
    border: 1px solid {BORDER_SUBTLE};
    border-radius: 10px;
}}
QLineEdit, QTextEdit {{
    background-color: {BG_ELEVATED};
    border: 1px solid {BORDER_SUBTLE};
    border-radius: 6px;
    padding: 6px 10px;
    color: {TEXT_PRIMARY};
}}
QLineEdit:focus {{
    border: 1px solid {ACCENT_CYAN};
}}
QPushButton {{
    background-color: {BG_ELEVATED};
    border: 1px solid {BORDER_SUBTLE};
    border-radius: 6px;
    padding: 6px 14px;
    color: {TEXT_PRIMARY};
}}
QPushButton:hover {{
    border-color: {ACCENT_CYAN};
}}
QPushButton#primaryBtn {{
    background-color: {ACCENT_CYAN_DIM};
    border-color: {ACCENT_CYAN};
    font-weight: 600;
}}
QPushButton#dangerBtn {{
    background-color: #451A1A;
    border-color: {STATUS_DANGER};
    color: {STATUS_DANGER};
    font-weight: 600;
}}
"""
