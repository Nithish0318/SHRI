"""Expose only the supported subset of the local broker schemas."""

from typing import Any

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
