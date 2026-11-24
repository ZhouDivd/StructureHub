"""StructAI 3D structural engineering viewer package (PyVista/VTK + PySide6)."""

from __future__ import annotations

import importlib
from typing import Any

from structai.viewer.state import (
    BACKGROUND_PRESETS,
    CameraPreset,
    DisplayOptions,
    ForceComponent,
    PickEvent,
    SceneBuildResult,
    ViewerFilter,
    ViewerMode,
    available_cases,
    compute_model_bounds,
    extract_story_elevations,
    filter_areas,
    filter_members,
    infer_area_story,
    infer_member_story,
    is_light_background,
    model_characteristic_span,
    parse_hex_rgb,
    resolve_background_color,
    resolve_default_case,
)

_SUBMODULE_EXPORTS: dict[str, str] = {
    "build_scene": "structai.viewer.scene",
    "resolve_pick_from_cell": "structai.viewer.picking",
    "format_pick_summary": "structai.viewer.picking",
    "ViewerCommand": "structai.viewer.ipc",
    "ViewerEvent": "structai.viewer.ipc",
    "ViewerIpcBridge": "structai.viewer.ipc",
    "apply_camera_preset": "structai.viewer.render",
    "populate_plotter": "structai.viewer.render",
    "render_snapshot": "structai.viewer.render",
    "render_multiview_grid": "structai.viewer.render",
    "render_deformed_animation": "structai.viewer.render",
    "ModelEditSession": "structai.viewer.editor",
    "RELEASE_PRESETS": "structai.viewer.editor",
    "RESTRAINT_PRESETS": "structai.viewer.editor",
    "StructAIViewerWindow": "structai.viewer.app",
    "launch_viewer": "structai.viewer.app",
}

_SUBMODULES = {
    "app",
    "diagrams",
    "editor",
    "glyphs",
    "ipc",
    "picking",
    "render",
    "scene",
    "state",
    "submodel",
    "workbench",
}


def __getattr__(name: str) -> Any:
    if name in _SUBMODULE_EXPORTS:
        module = importlib.import_module(_SUBMODULE_EXPORTS[name])
        return getattr(module, name)
    if name in _SUBMODULES:
        return importlib.import_module(f"structai.viewer.{name}")
    raise AttributeError(f"module 'structai.viewer' has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(__all__) | _SUBMODULES)


__all__ = [
    "BACKGROUND_PRESETS",
    "CameraPreset",
    "DisplayOptions",
    "ForceComponent",
    "ModelEditSession",
    "PickEvent",
    "RELEASE_PRESETS",
    "RESTRAINT_PRESETS",
    "SceneBuildResult",
    "StructAIViewerWindow",
    "ViewerCommand",
    "ViewerEvent",
    "ViewerFilter",
    "ViewerIpcBridge",
    "ViewerMode",
    "apply_camera_preset",
    "available_cases",
    "build_scene",
    "compute_model_bounds",
    "extract_story_elevations",
    "filter_areas",
    "filter_members",
    "format_pick_summary",
    "infer_area_story",
    "infer_member_story",
    "is_light_background",
    "launch_viewer",
    "model_characteristic_span",
    "parse_hex_rgb",
    "populate_plotter",
    "render_deformed_animation",
    "render_multiview_grid",
    "render_snapshot",
    "resolve_background_color",
    "resolve_default_case",
    "resolve_pick_from_cell",
]
