"""Thin entrypoint for `python -m shri`."""

from __future__ import annotations

import argparse
import sys

from shri.bootstrap import create_app_context


def _run_gui(smoke_close: bool = False) -> int:
    import asyncio

    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QSystemTrayIcon

    ctx = create_app_context()
    app = QApplication.instance() or QApplication(sys.argv)
    tray_available = QSystemTrayIcon.isSystemTrayAvailable()

    from shri.core.models import UserRequest
    from shri.providers.gemini import GeminiApiProvider
    from shri.providers.openai_api import OpenAiApiProvider
    from shri.ui.main_window import MainWindow
    from shri.ui.tray import ShriTray

    window: MainWindow | None = None
    tray: ShriTray | None = None

    def route_request(req: UserRequest, provider_id: str) -> str:
        routed = asyncio.run(
            ctx.router.route(
                req,
                selected_provider_id=provider_id,
                paid_api_enabled=ctx.settings.paid_api_enabled,
            )
        )
        if routed.budget_warning:
            return f"{routed.reply_text}\n[{routed.budget_warning}]"
        return routed.reply_text

    def toggle_paid_api(enabled: bool) -> None:
        ctx.settings = ctx.settings.model_copy(update={"paid_api_enabled": enabled})
        ctx.settings_store.save(ctx.settings)
        # Update registered paid providers' enabled flag
        for pid in ("gemini", "openai"):
            prov = ctx.provider_registry.get(pid)
            if isinstance(prov, (GeminiApiProvider, OpenAiApiProvider)):
                prov.set_paid_api_enabled(enabled)
        ctx.controller.update_permissions(cloud_enabled=enabled)
        if window is not None:
            window.refresh_badges()

    def save_api_key(secret_name: str, value: str) -> str:
        ctx.vault.set_secret(secret_name, value)
        return f"Saved '{secret_name}' securely in Windows Credential Manager."

    def chatgpt_signin() -> str:
        ok, msg = ctx.chatgpt_provider.sign_in_interactive()
        if ok:
            ctx.controller.update_permissions(cloud_enabled=True)
            if window is not None:
                window.refresh_badges()
        return f"ChatGPT OAuth: {msg}"

    def chatgpt_disconnect() -> str:
        ctx.chatgpt_provider.disconnect()
        if not ctx.settings.paid_api_enabled:
            ctx.controller.update_permissions(cloud_enabled=False)
            if window is not None:
                window.refresh_badges()
        return "ChatGPT OAuth: disconnected"

    def get_usage_summary() -> str:
        st = ctx.usage_tracker.status()
        return f"Estimated spend: {st.display_total} / ${st.limit_usd:.2f}"

    def do_quit() -> None:
        if tray is not None:
            tray.hide()
        if window is not None:
            window.mark_force_quit()
            window.close()
        ctx.shutdown()
        app.quit()

    def set_provider_model(provider_id: str, model_id: str) -> None:
        prov = ctx.provider_registry.get(provider_id)
        setter = getattr(prov, "set_model", None)
        if callable(setter):
            setter(model_id)

    oauth_ok, _ = asyncio.run(ctx.chatgpt_provider.health())
    if oauth_ok or ctx.settings.paid_api_enabled:
        ctx.controller.update_permissions(cloud_enabled=True)

    provider_ids = ctx.provider_registry.list_ids()
    caps = [ctx.provider_registry.get(pid).capabilities for pid in provider_ids]
    provider_models: dict[str, list[str]] = {}
    selected_models: dict[str, str] = {}
    for pid in provider_ids:
        prov = ctx.provider_registry.get(pid)
        discover = getattr(prov, "discover_models", None)
        if callable(discover):
            try:
                discovered = discover()
                if isinstance(discovered, list) and discovered:
                    provider_models[pid] = [str(m) for m in discovered]
                    if pid == "chatgpt_plan":
                        setter = getattr(prov, "set_model", None)
                        cur = getattr(prov, "model_id", None)
                        if callable(setter) and cur not in provider_models[pid]:
                            setter(provider_models[pid][0])
            except Exception:
                pass
        if pid not in provider_models:
            avail = getattr(prov, "AVAILABLE_MODELS", None)
            if avail:
                provider_models[pid] = list(avail)
        current_model = getattr(prov, "model_id", None)
        if isinstance(current_model, str):
            selected_models[pid] = current_model

    window = MainWindow(
        controller=ctx.controller,
        request_handler=ctx.request_handler,
        on_quit_requested=do_quit,
        tray_available=tray_available,
        provider_capabilities=caps,
        selected_provider=ctx.settings.provider,
        provider_models=provider_models,
        selected_models=selected_models,
        paid_api_enabled=ctx.settings.paid_api_enabled,
        on_route_request=route_request,
        on_model_changed=set_provider_model,
        on_toggle_paid_api=toggle_paid_api,
        on_save_api_key=save_api_key,
        on_chatgpt_signin=chatgpt_signin,
        on_chatgpt_disconnect=chatgpt_disconnect,
        on_get_usage_summary=get_usage_summary,
        initial_oauth_status="Connected (ChatGPT Plan)" if oauth_ok else "Not connected",
    )
    window.refresh_badges()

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

    return app.exec()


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
