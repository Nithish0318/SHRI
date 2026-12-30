"""Local OCR adapter implementing TextReader without silent model downloads."""

from __future__ import annotations

import shutil

from shri.core.ports import OcrResult


class LocalOcrReader:
    """Local-only TextReader returning unsupported status when no OCR engine is available."""

    def __init__(self, language: str = "eng") -> None:
        self._language = language

    def is_available(self) -> bool:
        return shutil.which("tesseract") is not None

    async def read(self, approved_crop: bytes) -> OcrResult:
        if not approved_crop:
            return OcrResult(text="", language=self._language)
        if not self.is_available():
            return OcrResult(text="", language="unsupported")
        # Tesseract subprocess path when tesseract binary is installed by user.
        import subprocess
        import tempfile
        from pathlib import Path

        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
            tmp.write(approved_crop)
            tmp_path = Path(tmp.name)
        try:
            proc = subprocess.run(
                ["tesseract", str(tmp_path), "stdout", "-l", self._language],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            if proc.returncode != 0:
                return OcrResult(text="", language="unsupported")
            return OcrResult(text=proc.stdout, language=self._language)
        finally:
            tmp_path.unlink(missing_ok=True)
