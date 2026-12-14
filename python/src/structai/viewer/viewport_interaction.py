"""Compatibility shim re-exporting symbols from ``structai.viewer.interaction``."""

from __future__ import annotations

from structai.viewer.interaction import (
    ViewportInteractionMixin,
    _import_optional,
    _infer_actor_kind,
    _point_in_polygon_2d,
    _role_str,
    area_section_label,
)

__all__ = [
    "ViewportInteractionMixin",
    "_import_optional",
    "_infer_actor_kind",
    "_point_in_polygon_2d",
    "_role_str",
    "area_section_label",
]
