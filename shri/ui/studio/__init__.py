"""SHRI Studio UI (QWebEngineView + QWebChannel) host, bridge, and presenter."""

from shri.ui.studio.bridge import StudioBridge
from shri.ui.studio.host import StudioWindow
from shri.ui.studio.presenter import StudioPresenter

__all__ = ["StudioBridge", "StudioPresenter", "StudioWindow"]
