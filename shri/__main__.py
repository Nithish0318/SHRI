"""Thin entrypoint for `python -m shri`."""

from __future__ import annotations

import argparse
import sys

from shri.bootstrap import create_app_context


def _run_gui(smoke_close: bool = False, use_classic: bool = False) -> int:
    import asyncio

    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QMainWindow, QSystemTrayIcon

    ctx = create_app_context()
    app = QApplication.instance() or QApplication(sys.argv)
    access = ctx.permission_manager.access
    from shri.ui.setup import configure_access

    if not smoke_close and not access.configured:
        configure_access(ctx)

    def refresh_apps() -> None:
        if access.has("apps"):
            ctx.app_index.refresh()

    if not smoke_close:
        refresh_apps()
        app_refresh = QTimer(app)
        app_refresh.timeout.connect(refresh_apps)
        app_refresh.start(300000)
    tray_available = QSystemTrayIcon.isSystemTrayAvailable()

    from shri.config.settings import AppearanceSettings, Settings
    from shri.core.models import RequestOrigin, UserRequest
    from shri.providers.custom import CustomOpenAiProvider
    from shri.providers.gemini import GeminiApiProvider
    from shri.providers.openai_api import OpenAiApiProvider
    from shri.ui.main_window import MainWindow
    from shri.ui.studio.host import StudioWindow, resolve_frontend_dist_dir
    from shri.ui.studio.presenter import StudioPresenter
    from shri.ui.tray import ShriTray
    from shri.ui.widgets.floating_orb import FloatingOrb

    window: QMainWindow | None = None
    floating_widget: FloatingOrb | None = None
    tray: ShriTray | None = None

    def _refresh_window() -> None:
        if window is not None:
            refresh = getattr(window, "refresh_badges", None)
            if callable(refresh):
                refresh()
        if floating_widget is not None:
            floating_widget.update_state(
                theme_id=ctx.settings.appearance.theme,
                mic_muted=ctx.controller.permissions.microphone_muted,
            )

    from shri.application.routing import RoutedReply

    def route_result(req: UserRequest, provider_id: str) -> RoutedReply:
        return asyncio.run(
            ctx.router.route(
                req,
                selected_provider_id=provider_id,
                approval_callback=ctx.voice_service.confirm
                if req.origin == RequestOrigin.SPOKEN
                else getattr(window, "approve_ticket_from_worker", None),
                paid_api_enabled=ctx.settings.paid_api_enabled,
            )
        )

    def route_request(req: UserRequest, provider_id: str) -> str:
        routed = route_result(req, provider_id)
        if routed.budget_warning:
            return f"{routed.reply_text}\n[{routed.budget_warning}]"
        return routed.reply_text

    def toggle_paid_api(enabled: bool) -> None:
        ctx.settings = ctx.settings.model_copy(update={"paid_api_enabled": enabled})
        ctx.settings_store.save(ctx.settings)
        # Update registered paid providers' enabled flag
        for pid in ("gemini", "openai", "custom"):
            prov = ctx.provider_registry.get(pid)
            if isinstance(prov, (GeminiApiProvider, OpenAiApiProvider, CustomOpenAiProvider)):
                prov.set_paid_api_enabled(enabled)
        ctx.controller.update_permissions(cloud_enabled=enabled)
        _refresh_window()

    def save_api_key(secret_name: str, value: str) -> str:
        if secret_name == "custom_api_key":
            provider = ctx.provider_registry.get("custom")
            assert isinstance(provider, CustomOpenAiProvider)
            ctx.vault.set_secret(provider.key_name(provider.endpoint), value)
            return "Saved for this endpoint."
        ctx.vault.set_secret(secret_name, value)
        return f"Saved '{secret_name}' securely in Windows Credential Manager."

    def chatgpt_signin() -> str:
        ok, msg = ctx.chatgpt_provider.sign_in_interactive()
        if ok:
            ctx.controller.update_permissions(cloud_enabled=True)
            _refresh_window()
        return f"ChatGPT OAuth: {msg}"

    def chatgpt_disconnect() -> str:
        ctx.chatgpt_provider.disconnect()
        if not ctx.settings.paid_api_enabled:
            ctx.controller.update_permissions(cloud_enabled=False)
            _refresh_window()
        return "ChatGPT OAuth: disconnected"

    def get_usage_summary() -> str:
        st = ctx.usage_tracker.status()
        return f"Estimated spend: {st.display_total} / ${st.limit_usd:.2f}"

    quitting = False

    def do_quit() -> None:
        nonlocal quitting
        if quitting:
            return
        quitting = True
        if floating_widget is not None:
            floating_widget.close()
        if tray is not None:
            tray.hide()
        if window is not None:
            mark_quit = getattr(window, "mark_force_quit", None)
            if callable(mark_quit):
                mark_quit()
            window.close()
        try:
            ctx.shutdown()
        finally:
            app.quit()

    def set_provider_model(provider_id: str, model_id: str) -> None:
        prov = ctx.provider_registry.get(provider_id)
        setter = getattr(prov, "set_model", None)
        if callable(setter):
            setter(model_id)

    def manage_access() -> None:
        configure_access(ctx)
        if isinstance(window, (StudioWindow, MainWindow)):
            window._tray_available = tray_available and access.has("background")
        refresh_apps()
        _refresh_window()

    def manage_apps() -> None:
        if not access.has("apps"):
            from PySide6.QtWidgets import QMessageBox

            QMessageBox.information(
                window, "Applications", "Enable installed applications in Access and models."
            )
            return
        from shri.ui.application_manager import ApplicationManager

        manager = ApplicationManager(ctx.app_index, window)
        manager.exec()
        manager.deleteLater()

    def show_window() -> None:
        if window is not None:
            window.show()
            window.raise_()
            window.activateWindow()

    def toggle_mute() -> None:
        target_muted = not ctx.controller.permissions.microphone_muted
        if target_muted:
            ctx.voice_service.stop_listening()
        else:
            ctx.voice_service.start_listening()
        _refresh_window()

    def pause_screen() -> None:
        ctx.controller.update_permissions(monitoring_mode="off")
        _refresh_window()

    def stop_all() -> None:
        ctx.voice_service.interrupt("tray_stop_all")
        ctx.voice_service.stop_listening()
        ctx.controller.stop_all("tray_stop_all")
        _refresh_window()

    def sync_floating_widget(appearance: AppearanceSettings) -> None:
        nonlocal floating_widget
        if appearance.floating_widget:
            if floating_widget is None:
                floating_widget = FloatingOrb(
                    show_window,
                    on_toggle_mute=toggle_mute,
                    on_stop_all=stop_all,
                    theme_id=appearance.theme,
                    always_on_top=True,
                )
            floating_widget.update_state(
                theme_id=appearance.theme,
                mic_muted=ctx.controller.permissions.microphone_muted,
            )
            floating_widget.show()
        elif floating_widget is not None:
            floating_widget.hide()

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

    oauth_status_str = "Connected (ChatGPT Plan)" if oauth_ok else "Not connected"

    def _build_classic_window() -> MainWindow:
        def _toggle_classic_mic(muted: bool) -> None:
            if muted:
                ctx.voice_service.stop_listening()
            else:
                ctx.voice_service.start_listening()

        def _on_classic_transcript(u: str, r: str, _p: str) -> None:
            w.spoken_input.emit(f"{ctx.settings.owner}: {u}")
            w.reply_ready.emit(r)

        w = MainWindow(
            controller=ctx.controller,
            request_handler=ctx.request_handler,
            on_quit_requested=do_quit,
            tray_available=tray_available and access.has("background"),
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
            on_toggle_mic_callback=_toggle_classic_mic,
            on_manage_apps=manage_apps,
            on_manage_access=manage_access,
            initial_oauth_status=oauth_status_str,
        )
        w.spoken_input.connect(w._transcript.append)
        ctx.voice_service.bind_callbacks(
            get_settings=lambda: ctx.settings,
            on_route_spoken=lambda req: route_result(req, ctx.settings.provider),
            on_transcript_event=_on_classic_transcript,
            approval_callback=w.approve_ticket_from_worker,
            on_error=lambda _err: w.refresh_requested.emit(),
        )
        w.refresh_badges()
        return w

    def _fallback_to_classic() -> None:
        nonlocal window
        old = window
        window = _build_classic_window()
        window.show()
        if old is not None:
            mark_quit = getattr(old, "mark_force_quit", None)
            if callable(mark_quit):
                mark_quit()
            old.close()

    def _update_settings(updated: Settings) -> None:
        ctx.settings = updated

    dist_dir = resolve_frontend_dist_dir()
    studio_available = (dist_dir / "index.html").exists()

    def _update_custom_model(url: str, model_name: str) -> None:
        prov = ctx.provider_registry.get("custom")
        if isinstance(prov, CustomOpenAiProvider):
            prov.configure(base_url=url, model_name=model_name)

    if use_classic or not studio_available:
        window = _build_classic_window()
    else:
        presenter = StudioPresenter(
            controller=ctx.controller,
            request_handler=ctx.request_handler,
            settings_store=ctx.settings_store,
            get_settings=lambda: ctx.settings,
            update_settings=_update_settings,
            notes=ctx.notes,
            reminders=ctx.reminders,
            usage_tracker=ctx.usage_tracker,
            provider_capabilities=caps,
            provider_models=provider_models,
            selected_models=selected_models,
            on_route_request=route_request,
            on_model_changed=set_provider_model,
            on_toggle_paid_api=toggle_paid_api,
            on_save_api_key=save_api_key,
            on_chatgpt_signin=chatgpt_signin,
            on_chatgpt_disconnect=chatgpt_disconnect,
            on_appearance_changed=sync_floating_widget,
            custom_label=lambda:ctx.custom_provider.display_name,
            on_custom_model_changed=_update_custom_model,
            voice_service=ctx.voice_service,
            permission_manager=ctx.permission_manager,
            initial_oauth_status=oauth_status_str,
        )
        studio_win = StudioWindow(
            presenter=presenter,
            controller=ctx.controller,
            event_bus=ctx.event_bus,
            on_quit_requested=do_quit,
            on_fallback_classic=_fallback_to_classic,
            on_manage_apps=manage_apps,
            on_manage_access=manage_access,
            tray_available=tray_available and access.has("background"),
            dist_dir=dist_dir,
        )
        window = studio_win

        def _on_voice_transcript(user_text: str, reply_text: str, provider_id: str) -> None:
            presenter.add_user_message(user_text)
            presenter.add_assistant_message(reply_text, provider_id=provider_id, status="final")
            studio_win.emit_snapshot_async("voice_transcript")

        def _on_voice_error(err: str | None) -> None:
            presenter.set_error(err)
            studio_win.emit_snapshot_async("voice_error")

        ctx.voice_service.bind_callbacks(
            get_settings=lambda: ctx.settings,
            on_route_spoken=lambda req: route_result(req, ctx.settings.provider),
            on_audio_levels=presenter.set_audio_levels,
            on_transcript_event=_on_voice_transcript,
            on_error=_on_voice_error,
            approval_callback=studio_win.approve_ticket_from_worker,
        )
        sync_floating_widget(ctx.settings.appearance)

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

    import signal
    import threading

    interrupted = threading.Event()
    timer = QTimer(app)
    timer.timeout.connect(lambda: do_quit() if interrupted.is_set() else None)
    timer.start(100)
    previous = signal.signal(signal.SIGINT, lambda *_: interrupted.set())
    app.aboutToQuit.connect(do_quit)
    try:
        return app.exec()
    finally:
        timer.stop()
        signal.signal(signal.SIGINT, previous)
        do_quit()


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
    parser.add_argument(
        "--classic-ui",
        action="store_true",
        help="Launch the classic native PySide6 window",
    )
    parser.add_argument(
        "--studio-ui",
        action="store_true",
        help="Launch the interactive Studio UI (default when bundle exists)",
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

    use_classic = bool(args.classic_ui) and not bool(args.studio_ui)
    return _run_gui(smoke_close=args.gui_smoke, use_classic=use_classic)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
