"""Windows built-in OCR (Windows.Media.Ocr) on cropped target window bounds."""

from __future__ import annotations

import json
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class OcrLineItem:
    """Single OCR-detected line with window-relative center coordinates."""

    text: str
    cx: int
    cy: int
    left: int
    top: int
    width: int
    height: int


def find_ocr_target(lines: list[OcrLineItem], query: str) -> OcrLineItem | None:
    """Find the best matching OCR line for a target label (exact first, then substring)."""
    needle = query.strip().casefold()
    if not needle:
        return None
    exact = [ln for ln in lines if ln.text.strip().casefold() == needle]
    if exact:
        return exact[0]
    partial = [ln for ln in lines if needle in ln.text.casefold()]
    if partial:
        return partial[0]
    # Word-overlap fallback for minor OCR typos
    q_words = {w for w in needle.split() if len(w) >= 3}
    if not q_words:
        return None
    scored: list[tuple[int, OcrLineItem]] = []
    for ln in lines:
        l_text = ln.text.casefold()
        hits = sum(1 for w in q_words if w in l_text)
        if hits:
            scored.append((hits, ln))
    if not scored:
        return None
    scored.sort(key=lambda pair: pair[0], reverse=True)
    if scored[0][0] * 2 >= len(q_words):
        return scored[0][1]
    return None


def _run_winrt_ocr_on_png(png_path: Path) -> list[OcrLineItem]:
    """Invoke Windows.Media.Ocr via PowerShell WinRT (zero external dependencies)."""
    ps_script = (
        "$ErrorActionPreference='Stop';"
        "Add-Type -AssemblyName System.Runtime.WindowsRuntime;"
        "[void][Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime];"
        "[void][Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics,ContentType=WindowsRuntime];"
        "[void][Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime];"
        "$asTaskGeneric=([System.WindowsRuntimeSystemExtensions].GetMethods()|"
        "Where-Object{$_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 "
        "-and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'})[0];"
        "function Await($op,$type){$m=$asTaskGeneric.MakeGenericMethod($type);"
        "$t=$m.Invoke($null,@($op));$t.Wait();return $t.Result};"
        "$file=Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync('"
        f"{str(png_path).replace(chr(39), chr(39) * 2)}"
        "')) ([Windows.Storage.StorageFile]);"
        "$stream=Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) "
        "([Windows.Storage.Streams.IRandomAccessStream]);"
        "$decoder=Await ([Windows.Graphics.Imaging."
        "BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging."
        "BitmapDecoder]);"
        "$bmp=Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging."
        "SoftwareBitmap]);"
        "$engine=[Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages();"
        "$res=Await ($engine.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult]);"
        "$out=@();"
        "foreach($line in $res.Lines){"
        "$words=$line.Words;"
        "if($words.Count -eq 0){continue};"
        "$minX=999999;$minY=999999;$maxX=0;$maxY=0;"
        "foreach($w in $words){$r=$w.BoundingRect;if($r.X -lt $minX){$minX=[int]$r."
        "X};if($r.Y -lt $minY){$minY=[int]$r.Y};if(($r.X+$r.Width) -gt "
        "$maxX){$maxX=[int]($r.X+$r.Width)};if(($r.Y+$r.Height) -gt "
        "$maxY){$maxY=[int]($r.Y+$r.Height)}};"
        "$out+=[pscustomobject]@{text=$line.Text;left=$minX;top=$minY;width=($maxX-$minX);height=($maxY-$minY);cx=[int](($minX+$maxX)/2);cy=[int](($minY+$maxY)/2)}"
        "};"
        "$out | ConvertTo-Json -Compress"
    )
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
        capture_output=True,
        text=True,
        timeout=12,
        check=False,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        return []
    raw = json.loads(proc.stdout.strip())
    items = [raw] if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
    return [
        OcrLineItem(
            text=str(it.get("text", "")),
            cx=int(it.get("cx", 0)),
            cy=int(it.get("cy", 0)),
            left=int(it.get("left", 0)),
            top=int(it.get("top", 0)),
            width=int(it.get("width", 0)),
            height=int(it.get("height", 0)),
        )
        for it in items
        if str(it.get("text", "")).strip()
    ]


def ocr_window_region(hwnd: int) -> tuple[tuple[int, int, int, int], list[OcrLineItem]]:
    """Capture the exact bounds of `hwnd` and run Windows built-in OCR on it."""
    import mss
    import mss.tools
    import win32gui

    left, top, right, bottom = win32gui.GetWindowRect(hwnd)
    width = max(1, right - left)
    height = max(1, bottom - top)
    bounds = (left, top, width, height)

    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
        tmp_path = Path(tmp.name)
    try:
        with mss.mss() as sct:
            shot = sct.grab({"left": left, "top": top, "width": width, "height": height})
            mss.tools.to_png(shot.rgb, shot.size, output=str(tmp_path))
        lines = _run_winrt_ocr_on_png(tmp_path)
        return bounds, lines
    finally:
        tmp_path.unlink(missing_ok=True)
