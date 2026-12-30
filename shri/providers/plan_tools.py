"""Expose only the supported subset of the local broker schemas."""

from typing import Any

from shri.tools.registry import StrictToolArgs
from shri.tools.windows import (
    LaunchAppArgs,
    MediaControlArgs,
    OpenBrowserUrlArgs,
    VolumeControlArgs,
)
from shri.tools.youtube import VideoArgs

_SCHEMAS: dict[str, type[StrictToolArgs]] = {
    "youtube_play": VideoArgs,
    "open_browser_url": OpenBrowserUrlArgs,
    "launch_app": LaunchAppArgs,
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
