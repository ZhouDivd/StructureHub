"""Composed viewer action mixins and Copilot host adapter."""

from __future__ import annotations

from structai.viewer.actions.copilot_host import _ViewerCopilotHost
from structai.viewer.actions.core_edit_actions import CoreEditActionsMixin
from structai.viewer.actions.docks_panels import DocksPanelsMixin
from structai.viewer.actions.file_export_actions import FileExportActionsMixin
from structai.viewer.actions.load_edit_actions import LoadEditActionsMixin
from structai.viewer.actions.menus_toolbar import MenusToolbarMixin
from structai.viewer.actions.scene_asset_actions import SceneAssetActionsMixin
from structai.viewer.actions.window_io_actions import WindowIoActionsMixin


class ExportActionsMixin(SceneAssetActionsMixin, FileExportActionsMixin):
    """Composed export, file-open, dialog, and architectural scene asset mixin."""


class EditActionsMixin(LoadEditActionsMixin, CoreEditActionsMixin):
    """Composed selection, isolate/hide, geometry, load, and save edit mixin."""


class MenusDocksMixin(DocksPanelsMixin, MenusToolbarMixin):
    """Composed UI shell mixin for menus, toolbar, central area, and drawer panels."""


__all__ = [
    "CoreEditActionsMixin",
    "DocksPanelsMixin",
    "EditActionsMixin",
    "ExportActionsMixin",
    "FileExportActionsMixin",
    "LoadEditActionsMixin",
    "MenusDocksMixin",
    "MenusToolbarMixin",
    "SceneAssetActionsMixin",
    "WindowIoActionsMixin",
    "_ViewerCopilotHost",
]
