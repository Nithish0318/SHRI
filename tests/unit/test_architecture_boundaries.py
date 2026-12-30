"""AST import boundary tests enforcing unidirectional architecture."""

from __future__ import annotations

import ast
from pathlib import Path

SHRI_ROOT = Path(__file__).resolve().parents[2] / "shri"


def _iter_imports(py_file: Path) -> list[str]:
    tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    imports: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.append(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            imports.append(node.module)
    return imports


def test_core_has_no_adapter_ui_db_or_vendor_imports() -> None:
    forbidden_prefixes = (
        "PySide6",
        "sqlite3",
        "keyring",
        "psutil",
        "win32",
        "pywinauto",
        "google",
        "openai",
        "mss",
        "cv2",
        "sounddevice",
        "shri.ui",
        "shri.memory",
        "shri.providers",
        "shri.tools",
        "shri.monitoring",
        "shri.voice",
        "shri.security",
        "shri.services",
        "shri.application",
    )
    for py_file in (SHRI_ROOT / "core").rglob("*.py"):
        for mod in _iter_imports(py_file):
            assert not mod.startswith(forbidden_prefixes), (
                f"Core module {py_file.name} must not import '{mod}'"
            )


def test_application_has_no_ui_sql_or_vendor_sdk_imports() -> None:
    forbidden_prefixes = (
        "PySide6",
        "sqlite3",
        "google.genai",
        "openai",
        "pywinauto",
        "mss",
        "cv2",
        "sounddevice",
        "shri.ui",
        "shri.memory",
    )
    for py_file in (SHRI_ROOT / "application").rglob("*.py"):
        for mod in _iter_imports(py_file):
            assert not mod.startswith(forbidden_prefixes), (
                f"Application module {py_file.name} must not import '{mod}'"
            )


def test_ui_widgets_do_not_import_database_or_tool_executors() -> None:
    forbidden_prefixes = (
        "sqlite3",
        "shri.memory",
        "shri.providers",
        "shri.tools",
        "shri.application.execute_tool",
    )
    for py_file in (SHRI_ROOT / "ui").rglob("*.py"):
        for mod in _iter_imports(py_file):
            assert not mod.startswith(forbidden_prefixes), (
                f"UI module {py_file.name} must not import '{mod}'"
            )
