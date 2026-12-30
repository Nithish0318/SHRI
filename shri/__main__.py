"""Thin entrypoint for `python -m shri`."""

from __future__ import annotations

import argparse
import sys

from shri.bootstrap import create_app_context


def _run_gui(smoke_close: bool = False) -> int:
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QSystemTrayIcon

    ctx = create_app_context()
    app = QApplication.instance() or QApplication(sys.argv)
    tray_available = QSystemTrayIcon.isSystemTrayAvailable()

    from shri.ui.main_window import MainWindow
    from shri.ui.tray import ShriTray

    window: MainWindow | None = None
    tray: ShriTray | None = None

    def do_quit() -> None:
        if tray is not None:
            tray.hide()
        if window is not None:
            window.mark_force_quit()
            window.close()
        ctx.shutdown()
        app.quit()

    window = MainWindow(
        controller=ctx.controller,
        request_handler=ctx.request_handler,
        on_quit_requested=do_quit,
        tray_available=tray_available,
    )

    def show_window() -> None:
        window.show()
        window.raise_()
        window.activateWindow()

    def toggle_mute() -> None:
        ctx.controller.update_permissions(
            microphone_muted=not ctx.controller.permissions.microphone_muted
        )
        window.refresh_badges()

    def pause_screen() -> None:
        ctx.controller.update_permissions(monitoring_mode="off")
        window.refresh_badges()

    def stop_all() -> None:
        ctx.controller.stop_all("tray_stop_all")
        window.refresh_badges()

    if tray_available:
        tray = ShriTray(
            on_show=show_window,
            on_talk=show_window,
            on_toggle_mute=toggle_mute,
            on_pause_screen=pause_screen,
            on_stop_all=stop_all,
            on_settings=show_window,
            on_quit=do_quit,
            parent=window,
        )
        tray.show()

    window.show()
    if smoke_close:
        QTimer.singleShot(50, do_quit)

    return int(app.exec())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="shri", description="SHRI Windows desktop assistant")
    parser.add_argument(
        "--smoke",
        action="store_true",
        help="Run a bounded startup/shutdown smoke check and exit",
    )
    parser.add_argument(
        "--gui-smoke",
        action="store_true",
        help="Launch the PySide6 window briefly and close cleanly",
    )
    args = parser.parse_args(argv)

    if args.smoke:
        ctx = create_app_context()
        try:
            print(
                f"SHRI smoke OK: owner={ctx.settings.owner}, "
                f"provider={ctx.settings.provider}, "
                f"monitoring={ctx.settings.monitoring_mode}, "
                f"mic_muted={ctx.settings.microphone_muted}"
            )
            return 0
        finally:
            ctx.shutdown()

    return _run_gui(smoke_close=args.gui_smoke)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
