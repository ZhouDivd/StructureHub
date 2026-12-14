"""Procedural surrounding-scene generation package for StructAI-Hub."""

from __future__ import annotations

from structai.export.env.generator import (
    add_custom_scene_elements_to_usm,
    compute_site_footprint_usm,
    generate_surrounding_scene_for_usm,
)
from structai.export.env.materials import (
    CUSTOM_ELEMENT_KINDS,
    SURROUNDING_SCENE_PRESETS,
    clamp_radius,
)
from structai.export.env.primitives import _SceneMeshBuilder

__all__ = [
    "CUSTOM_ELEMENT_KINDS",
    "SURROUNDING_SCENE_PRESETS",
    "_SceneMeshBuilder",
    "add_custom_scene_elements_to_usm",
    "clamp_radius",
    "compute_site_footprint_usm",
    "generate_surrounding_scene_for_usm",
]
