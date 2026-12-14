"""3D viewport interaction, picking, Window/Crossing box selection, multi-selection, and view cuts."""

from __future__ import annotations

from structai.usm.naming import area_section_label

from .camera_views import CameraViewsMixin
from .context_menu import ContextMenuMixin
from .highlights import HighlightsMixin
from .picking_select import (
    PickingSelectMixin,
    _import_optional,
    _infer_actor_kind,
    _point_in_polygon_2d,
    _role_str,
)
from .scene_drag import SceneDragMixin


class ViewportInteractionMixin(
    CameraViewsMixin,
    PickingSelectMixin,
    SceneDragMixin,
    ContextMenuMixin,
    HighlightsMixin,
):
    """CAD/ETABS mouse handling, picking, box select, multi-select highlights, and view presets."""


__all__ = [
    "CameraViewsMixin",
    "ContextMenuMixin",
    "HighlightsMixin",
    "PickingSelectMixin",
    "SceneDragMixin",
    "ViewportInteractionMixin",
    "_import_optional",
    "_infer_actor_kind",
    "_point_in_polygon_2d",
    "_role_str",
    "area_section_label",
]
