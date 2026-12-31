"""Manual Windows integration run. Explicit opt-in, synthetic records only."""

import sys
import tempfile
import time
import uuid
from pathlib import Path

from shri.bootstrap import create_app_context
from shri.core.models import RequestOrigin, UserRequest
from shri.security.access import LABELS


def fixture(title: str) -> None:
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import (
        QApplication,
        QLineEdit,
        QListWidget,
        QMenuBar,
        QPushButton,
        QVBoxLayout,
        QWidget,
    )

    app = QApplication([])
    window = QWidget()
    window.setWindowTitle(title)
    layout = QVBoxLayout(window)
    menu_bar = QMenuBar()
    menu = menu_bar.addMenu("Options")
    menu.addAction("Example")
    menu.aboutToShow.connect(lambda: print("menu opened", flush=True))
    layout.setMenuBar(menu_bar)
    edit = QLineEdit()
    edit.setAccessibleName("Notes")
    edit.textChanged.connect(
        lambda value: print("fixture", value in {"Alpha", "Beta"}, len(value), flush=True)
    )
    layout.addWidget(edit)
    for name in ("Continue", "Back"):
        button = QPushButton(name)
        button.clicked.connect(lambda checked=False, b=button: b.setText("Complete"))
        layout.addWidget(button)
    items = QListWidget()
    items.addItems([str(i) for i in range(100)])
    items.verticalScrollBar().valueChanged.connect(lambda v: print("scroll", v > 0, flush=True))
    layout.addWidget(items)
    window.show()
    window.activateWindow()
    QTimer.singleShot(45000, app.quit)
    app.exec()


def main() -> None:
    import subprocess

    from shri.tools.desktop import focus, windows
    from shri.tools.youtube import VideoArgs, YouTube

    with tempfile.TemporaryDirectory() as tmp:
        ctx = create_app_context(runtime_dir=Path(tmp))
        ctx.permission_manager.access.save("Trusted Desktop", set(LABELS))

        def command(text: str) -> None:
            start = time.perf_counter()
            response = ctx.request_handler.handle(
                UserRequest(uuid.uuid4().hex, RequestOrigin.TYPED, text),
                approval_callback=lambda ticket: False,
            )
            print(
                text, response.kind, round(1000 * (time.perf_counter() - start)), "ms", flush=True
            )

        try:
            for text in (
                []
                if "--controls" in sys.argv
                else [
                    "Open Calculator",
                    "Open Notepad",
                    "Open Chrome",
                    "Tally open pannu",
                    "Open Tally Prime",
                    "Focus Calculator",
                    "What time is it?",
                ]
            ):
                command(text)
            title = "Navigation wizard " + uuid.uuid4().hex[:10]
            process = subprocess.Popen([sys.executable, "-m", "scripts.check_windows", title])
            try:
                for _ in range(50):
                    matches = [hwnd for hwnd, t, _ in windows() if t == title]
                    if matches:
                        break
                    time.sleep(0.2)
                assert len(matches) == 1
                focus(matches[0])
                ctx.request_handler.context.record_window(title)
                command("Enter Notes as Alpha")
                for name, args in [
                    ("ui_key", {"keys": "ctrl+a"}),
                    ("ui_type", {"text": "Beta"}),
                ]:
                    r = ctx.request_handler.invoke(
                        UserRequest(uuid.uuid4().hex, RequestOrigin.TYPED, name),
                        name,
                        dict(title_substring=title, **args),
                        lambda ticket: True,
                    )
                    print(name, r.kind, flush=True)
                command("Click Continue")
                command("scroll down")
                command("Open menu Options")
                time.sleep(0.6)
            finally:
                if process.poll() is None:
                    process.terminate()
                process.wait()
            if "--controls" in sys.argv:
                return
            y = YouTube()
            try:
                status, _, _ = y.execute(VideoArgs(query="Me at the zoo jawed"))
                print("video", status, y.active(), flush=True)
                if y.active():
                    print("pause", y.media("pause")[0], flush=True)
            finally:
                y.close()
        finally:
            ctx.shutdown()


if __name__ == "__main__":
    if sys.argv[1:] in (["--live"], ["--controls"]):
        main()
    elif len(sys.argv) == 2 and sys.argv[1].startswith("Navigation wizard "):
        fixture(sys.argv[1])
