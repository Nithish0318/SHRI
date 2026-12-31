"""Expose only the supported subset of the local broker schemas."""

from typing import Any

from shri.tools.desktop import (
    DesktopArgs,
    UiClickArgs,
    UiInspectArgs,
    UiInvokeArgs,
    UiKeyArgs,
    UiScrollArgs,
    UiTypeArgs,
)
from shri.tools.registry import StrictToolArgs
from shri.tools.windows import (
    MediaControlArgs,
    OpenBrowserUrlArgs,
    VolumeControlArgs,
    WindowControlArgs,
)
from shri.tools.youtube import VideoArgs


class AppName(StrictToolArgs):
    """Installed application display name or alias. No path or arguments."""

    app_id: str


_SCHEMAS: dict[str, type[StrictToolArgs]] = {
    "youtube_play": VideoArgs,
    "open_browser_url": OpenBrowserUrlArgs,
    "launch_app": AppName,
    "window_control": WindowControlArgs,
    "media_control": MediaControlArgs,
    "volume_control": VolumeControlArgs,
    "ui_inspect": UiInspectArgs,
    "ui_invoke": UiInvokeArgs,
    "ui_click": UiClickArgs,
    "ui_type": UiTypeArgs,
    "ui_key": UiKeyArgs,
    "ui_scroll": UiScrollArgs,
    "desktop_control": DesktopArgs,
}


def functions(names: tuple[str, ...]) -> list[Any]:
    return [
        {
            "type": "function",
            "name": name,
            "parameters": schema.model_json_schema(),
            "strict": False,
        }
        for name, schema in _SCHEMAS.items()
        if name in names
    ]


def chat_functions(names: tuple[str, ...]) -> list[dict[str, Any]]:
    """OpenAI Chat Completions API `tools` format."""
    return [
        {
            "type": "function",
            "function": {
                "name": name,
                "description": (schema.__doc__ or f"Execute {name}").strip(),
                "parameters": schema.model_json_schema(),
            },
        }
        for name, schema in _SCHEMAS.items()
        if name in names
    ]
