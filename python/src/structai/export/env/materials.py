"""Preset constants, material palettes, and clamping helpers for procedural scenes."""

from __future__ import annotations

SURROUNDING_SCENE_PRESETS: tuple[str, ...] = (
    "city_plaza",
    "campus_park",
    "industrial_park",
    "waterfront",
    "sakura_garden",
)

CUSTOM_ELEMENT_KINDS: tuple[str, ...] = (
    "building",
    "tree",
    "sakura_tree",
    "pine_tree",
    "road",
    "plaza",
    "water",
    "lawn",
    "streetlamp",
    "bench",
    "car",
    "wall",
)

# Material tuples: (name, hex_color, alpha, metallic, roughness, double_sided)
MatSpec = tuple[str, str, float, float, float, bool]

_MAT_ASPHALT: MatSpec = ("Asphalt_Road", "#3b424d", 1.0, 0.02, 0.88, False)
_MAT_LANE_MARK: MatSpec = ("Road_Marking", "#eef2f6", 1.0, 0.0, 0.72, False)
_MAT_PLAZA_STONE: MatSpec = ("Plaza_Stone", "#cbd5e1", 1.0, 0.02, 0.84, False)
_MAT_PLAZA_WARM: MatSpec = ("Plaza_WarmTile", "#d6cfc2", 1.0, 0.02, 0.82, False)
_MAT_LAWN: MatSpec = ("Park_Lawn", "#6aa84f", 1.0, 0.0, 0.92, False)
_MAT_LAWN_SAKURA: MatSpec = ("Sakura_Lawn", "#74b457", 1.0, 0.0, 0.92, False)
_MAT_WATER: MatSpec = ("Water_Surface", "#38a3d1", 0.78, 0.08, 0.12, True)
_MAT_QUAY_STONE: MatSpec = ("Quay_Stone", "#94a3b8", 1.0, 0.03, 0.80, False)
_MAT_TRUNK: MatSpec = ("Tree_Trunk", "#6b4c3b", 1.0, 0.02, 0.90, False)
_MAT_LEAF_GREEN_1: MatSpec = ("Foliage_Emerald", "#3d8b40", 1.0, 0.0, 0.86, False)
_MAT_LEAF_GREEN_2: MatSpec = ("Foliage_Sage", "#52a447", 1.0, 0.0, 0.86, False)
_MAT_LEAF_PINE: MatSpec = ("Foliage_Pine", "#2d6a4f", 1.0, 0.0, 0.86, False)
_MAT_SAKURA_1: MatSpec = ("Sakura_Blossom", "#f9a8c9", 1.0, 0.02, 0.76, False)
_MAT_SAKURA_2: MatSpec = ("Sakura_PetalLight", "#fbcfe8", 1.0, 0.02, 0.74, False)
_MAT_LAMP_POLE: MatSpec = ("Lamp_Pole", "#334155", 1.0, 0.68, 0.38, False)
_MAT_LAMP_GLOW: MatSpec = ("Lamp_Glow", "#fef08a", 1.0, 0.05, 0.25, False)
_MAT_WOOD_BENCH: MatSpec = ("Wood_Bench", "#b47b48", 1.0, 0.02, 0.78, False)
_MAT_GLASS_BAND: MatSpec = ("Context_Glass", "#67b7dc", 0.76, 0.25, 0.14, True)
_MAT_PARAPET: MatSpec = ("Context_Trim", "#94a3b8", 1.0, 0.10, 0.72, False)
_MAT_TIRE: MatSpec = ("Car_Tire", "#1e293b", 1.0, 0.05, 0.82, False)
_MAT_WALL_STONE: MatSpec = ("Perimeter_Wall", "#cbd5e1", 1.0, 0.02, 0.85, False)

_CONTEXT_BODY_MATS: tuple[MatSpec, ...] = (
    ("Context_WarmGray", "#d8dce3", 1.0, 0.05, 0.78, False),
    ("Context_Sandstone", "#d6ccb8", 1.0, 0.04, 0.80, False),
    ("Context_Slate", "#9aa5b5", 1.0, 0.08, 0.74, False),
    ("Context_Terracotta", "#c99683", 1.0, 0.04, 0.80, False),
)

_CAR_BODY_MATS: tuple[MatSpec, ...] = (
    ("Car_Silver", "#cbd5e1", 1.0, 0.65, 0.28, False),
    ("Car_Blue", "#3b82f6", 1.0, 0.60, 0.28, False),
    ("Car_White", "#f1f5f9", 1.0, 0.45, 0.30, False),
    ("Car_Red", "#ef4444", 1.0, 0.55, 0.30, False),
)


def clamp_radius(val: float) -> float:
    """Clamp procedural surrounding-scene radius in meters to ``[24.0, 120.0]``."""
    return min(max(float(val), 24.0), 120.0)


__all__ = [
    "CUSTOM_ELEMENT_KINDS",
    "SURROUNDING_SCENE_PRESETS",
    "MatSpec",
    "_CAR_BODY_MATS",
    "_CONTEXT_BODY_MATS",
    "_MAT_ASPHALT",
    "_MAT_GLASS_BAND",
    "_MAT_LAMP_GLOW",
    "_MAT_LAMP_POLE",
    "_MAT_LANE_MARK",
    "_MAT_LAWN",
    "_MAT_LAWN_SAKURA",
    "_MAT_LEAF_GREEN_1",
    "_MAT_LEAF_GREEN_2",
    "_MAT_LEAF_PINE",
    "_MAT_PARAPET",
    "_MAT_PLAZA_STONE",
    "_MAT_PLAZA_WARM",
    "_MAT_QUAY_STONE",
    "_MAT_SAKURA_1",
    "_MAT_SAKURA_2",
    "_MAT_TIRE",
    "_MAT_TRUNK",
    "_MAT_WALL_STONE",
    "_MAT_WATER",
    "_MAT_WOOD_BENCH",
    "clamp_radius",
]
