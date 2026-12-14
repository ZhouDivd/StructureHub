"""Procedural surrounding-scene (.glb) generator for StructAI-Hub AI Copilot & walkthroughs."""

from __future__ import annotations

from structai.export.env import (
    CUSTOM_ELEMENT_KINDS,
    SURROUNDING_SCENE_PRESETS,
    _SceneMeshBuilder,
    add_custom_scene_elements_to_usm,
    clamp_radius,
    compute_site_footprint_usm,
    generate_surrounding_scene_for_usm,
)

__all__ = [
    "CUSTOM_ELEMENT_KINDS",
    "SURROUNDING_SCENE_PRESETS",
    "_SceneMeshBuilder",
    "add_custom_scene_elements_to_usm",
    "clamp_radius",
    "compute_site_footprint_usm",
    "generate_surrounding_scene_for_usm",
]
