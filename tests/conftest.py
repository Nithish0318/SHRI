"""Shared pytest fixtures for headless unit and integration tests."""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture
def tmp_runtime_dir(tmp_path: Path) -> Path:
    """Isolated temporary runtime directory (never touches %LOCALAPPDATA%)."""
    runtime_dir = tmp_path / "shri_runtime"
    runtime_dir.mkdir(parents=True, exist_ok=True)
    return runtime_dir
