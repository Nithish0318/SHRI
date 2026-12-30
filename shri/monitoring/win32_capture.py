"""Concrete Win32 foreground observer and MSS/OpenCV region capturer."""

from __future__ import annotations

import time

import psutil

from shri.monitoring.capture import CapturedFrame
from shri.monitoring.scope import CaptureRegion, ForegroundSnapshot


class Win32ForegroundObserver:
    """Reads current Win32 foreground window identity without storing full titles."""

    def snapshot(self) -> ForegroundSnapshot:
        try:
            import win32gui
            import win32process

            hwnd = int(win32gui.GetForegroundWindow())
            if hwnd <= 0:
                return ForegroundSnapshot(
                    hwnd=0,
                    process_id=0,
                    process_name="",
                    process_start_time=0.0,
                    app_alias="unknown",
                    is_system_locked=True,
                    target_exists=False,
                )

            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            title = str(win32gui.GetWindowText(hwnd) or "")
            is_min = bool(win32gui.IsIconic(hwnd))
            proc = psutil.Process(int(pid))
            proc_name = proc.name()
            start_time = float(proc.create_time())
            is_locked = proc_name.lower() == "lockapp.exe"

            return ForegroundSnapshot(
                hwnd=hwnd,
                process_id=int(pid),
                process_name=proc_name,
                process_start_time=start_time,
                app_alias=proc_name.removesuffix(".exe"),
                window_title_hint=title[:120],
                is_minimized=is_min,
                is_system_locked=is_locked,
                target_exists=True,
            )
        except Exception:
            return ForegroundSnapshot(
                hwnd=0,
                process_id=0,
                process_name="",
                process_start_time=0.0,
                app_alias="unknown",
                target_exists=False,
            )


class MssRegionCapturer:
    """Captures an explicitly bounded visible region via MSS and downscales via OpenCV."""

    TARGET_WIDTH = 320

    def capture_window(
        self,
        snapshot: ForegroundSnapshot,
        *,
        generation: int,
        region: CaptureRegion | None = None,
    ) -> CapturedFrame | None:
        if region is None or region.width <= 0 or region.height <= 0:
            # Never silently fall back to full desktop capture.
            return None
        if snapshot.is_minimized or snapshot.is_obscured or snapshot.is_system_locked:
            return None

        import cv2
        import mss
        import numpy as np

        monitor = {
            "left": region.left,
            "top": region.top,
            "width": region.width,
            "height": region.height,
        }
        with mss.mss() as sct:
            raw = sct.grab(monitor)
            arr = np.asarray(raw)
            gray = cv2.cvtColor(arr, cv2.COLOR_BGRA2GRAY)
            h, w = gray.shape
            if w > self.TARGET_WIDTH:
                new_h = max(1, int(h * (self.TARGET_WIDTH / w)))
                resized = cv2.resize(gray, (self.TARGET_WIDTH, new_h), interpolation=cv2.INTER_AREA)
            else:
                resized = gray
            ok, encoded = cv2.imencode(".png", gray)
            png_bytes = encoded.tobytes() if ok else b""

        return CapturedFrame(
            generation=generation,
            width=int(resized.shape[1]),
            height=int(resized.shape[0]),
            grayscale_bytes=resized.tobytes(),
            raw_image_bytes=png_bytes,
            monotonic_time=time.monotonic(),
        )
