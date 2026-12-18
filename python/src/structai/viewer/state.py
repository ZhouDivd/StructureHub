"""Shared state models, enums, and pure filtering helpers for the StructAI 3D viewer."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, Field

from structai.usm import Area, Member, Node, UsmModel


class ViewerMode(str, Enum):
    """Display modes supported by the StructAI VTK viewer."""

    MODEL = "model"
    DEFORMED = "deformed"
    FORCE_DIAGRAM = "force_diagram"
    MODAL = "modal"
    UTILIZATION = "utilization"


class ForceComponent(str, Enum):
    """Internal force components stored in ``MemberForceResult``."""

    P = "p"
    V2 = "v2"
    V3 = "v3"
    T = "t"
    M2 = "m2"
    M3 = "m3"


class CameraPreset(str, Enum):
    """Standard engineering camera views."""

    ISO = "iso"
    TOP = "top"
    FRONT = "front"
    RIGHT = "right"


class ColorBy(str, Enum):
    """Attribute coloring schemes for ``ViewerMode.MODEL``."""

    ROLE = "role"
    SECTION = "section"
    MATERIAL = "material"
    STORY = "story"
    DC_BAND = "dc_band"


class VisualStyle(str, Enum):
    """Revit-inspired architectural and structural visual styles."""

    WIREFRAME = "wireframe"
    HIDDEN_LINE = "hidden_line"
    SHADED = "shaded"
    REALISTIC = "realistic"


class ViewerFilter(BaseModel):
    """Declarative visibility filter applied before building scene meshes."""

    stories: list[str] = Field(default_factory=list)
    groups: list[str] = Field(default_factory=list)
    roles: list[str] = Field(default_factory=list)
    section_ids: list[str] = Field(default_factory=list)
    member_ids: list[str] = Field(default_factory=list)
    area_ids: list[str] = Field(default_factory=list)
    hidden_member_ids: list[str] = Field(default_factory=list)
    hidden_area_ids: list[str] = Field(default_factory=list)
    clip_box: tuple[float, float, float, float, float, float] | None = None


class DisplayOptions(BaseModel):
    """Rendering and post-processing options for a viewer scene build."""

    mode: ViewerMode = ViewerMode.MODEL
    case_name: str = ""
    modal_index: int = 1
    force_component: ForceComponent = ForceComponent.M3
    scale_factor: float | None = None
    diagram_scale: float | None = None
    show_undeformed_ghost: bool = True
    show_extruded_sections: bool = True
    single_line_contours: bool = True
    line_width: float = Field(default=4.5, ge=1.0, le=12.0)
    show_nodes: bool = False
    show_supports: bool = False
    show_loads: bool = False
    show_local_axes: bool = False
    show_areas: bool = True
    show_value_labels: bool = True
    show_all_labels: bool = True
    label_font_size: int = Field(default=10, ge=6, le=32)
    label_font_family: Literal["arial", "courier", "times"] = "arial"
    export_scale: int = Field(default=2, ge=1, le=4)
    area_opacity: float = Field(default=0.55, ge=0.0, le=1.0)
    background_color: str = "#eef1f6"
    camera_preset: CameraPreset = CameraPreset.ISO
    color_by: ColorBy = ColorBy.ROLE
    gradient_background: bool = True
    anti_aliasing: bool = True
    show_orientation_widget: bool = True
    cmap_override: str = ""
    cmap_reverse: bool = False
    clim_locked: bool = False
    clim_min: float = 0.0
    clim_max: float = 1.0
    n_colors: int = Field(default=256, ge=2, le=256)
    animation_factor: float = Field(default=1.0, ge=-1.0, le=1.0)
    visual_style: VisualStyle = VisualStyle.SHADED
    enable_ssao: bool = True
    detail_level: Literal["auto", "coarse", "fine"] = "auto"
    show_member_edges: bool = True
    extrude_areas: bool = True


class PickEvent(BaseModel):
    """Payload emitted when the user selects a structural object in VTK."""

    object_type: Literal["member", "area", "node", "scene_asset", "none"] = "none"
    object_id: str = ""
    source_guid: str | None = None
    label: str = ""
    role: str = ""
    section_id: str = ""
    material_id: str = ""
    story: str = ""
    group: str = ""
    world_point: tuple[float, float, float] | None = None
    metrics: dict[str, float | str] = Field(default_factory=dict)


@dataclass(slots=True)
class SceneBuildResult:
    """Container of PyVista datasets and scalar metadata produced by ``build_scene``."""

    member_lines: Any | None = None
    member_solids: Any | None = None
    member_solids_by_material: dict[str, Any] = field(default_factory=dict)
    effective_detail_level: str = "fine"
    area_surface: Any | None = None
    ghost_lines: Any | None = None
    nodes_cloud: Any | None = None
    supports_glyphs: Any | None = None
    loads_glyphs: Any | None = None
    load_label_positions: np.ndarray | None = None
    load_label_texts: list[str] = field(default_factory=list)
    local_axes_glyphs: Any | None = None
    diagram_mesh: Any | None = None
    diagram_outline: Any | None = None
    member_ids_rendered: list[str] = field(default_factory=list)
    area_ids_rendered: list[str] = field(default_factory=list)
    node_ids_rendered: list[str] = field(default_factory=list)
    scalar_name: str = ""
    scalar_title: str = ""
    scalar_range: tuple[float, float] = (0.0, 1.0)
    categorical_entries: list[tuple[str, str]] = field(default_factory=list)
    auto_scale_used: float = 1.0
    max_displacement_mm: float = 0.0
    case_used: str = ""
    stats: dict[str, Any] = field(default_factory=dict)


_EXPLICIT_STORY_GROUP_RE = re.compile(
    r"^(?:story\s*\d+|\d+\s*f|level\s*\d+)$",
    re.IGNORECASE,
)

_GROUP_PREFIX_LABELS: tuple[tuple[tuple[str, ...], str], ...] = (
    (("TC_", "TOP_", "UC_"), "上弦 (Top Chord)"),
    (("BC_", "BOT_", "LC_"), "下弦 (Bottom Chord)"),
    (("WD_", "WEB_", "DIAG_"), "腹杆 (Web / Diagonal)"),
    (("RING_",), "环杆 (Ring)"),
    (("RIB_", "RAD_"), "肋杆 (Rib / Radial)"),
    (("COL_",), "柱 (Column)"),
    (("BM_",), "梁 (Beam)"),
    (("BR_",), "支撑 (Brace)"),
)

_ROLE_GROUP_LABELS: dict[str, str] = {
    "column": "柱 (Column)",
    "beam": "梁 (Beam)",
    "brace": "斜撑 (Brace)",
    "truss": "桁架 (Truss)",
}


def has_story_concept(model: UsmModel) -> bool:
    """Return True when ``model`` represents a building with discrete floors/stories.

    Space grids, domes, trusses, arches, and pure cable/shell networks have no story
    concept and return False.
    """
    if model.stories:
        return True
    if not model.members and not model.areas:
        return False
    if any((m.role or "").strip().lower() == "column" for m in model.members):
        return True
    if any((a.type or "").strip().lower() in ("wall", "slab") for a in model.areas):
        return True
    if any(_EXPLICIT_STORY_GROUP_RE.match((m.group or "").strip()) for m in model.members):
        return True
    return False


def infer_member_group(member: Member) -> str:
    """Return a clean structural group label for space structures and frames."""
    grp = (member.group or "").strip()
    if grp:
        return grp
    upper_id = (member.id or "").strip().upper()
    for prefixes, label in _GROUP_PREFIX_LABELS:
        if upper_id.startswith(prefixes):
            return label
    return _ROLE_GROUP_LABELS.get((member.role or "").strip().lower(), "其他 (Other)")


def extract_member_groups(model: UsmModel) -> list[str]:
    """Return deduplicated member group labels in deterministic order."""
    seen: dict[str, None] = {}
    for m in model.members:
        seen.setdefault(infer_member_group(m), None)
    return list(seen.keys())


def _cluster_story_zs(zs: list[float], tol: float) -> list[float]:
    clusters: list[float] = []
    for z in sorted(zs):
        if not clusters or abs(z - clusters[-1]) > tol:
            clusters.append(z)
        else:
            clusters[-1] = 0.5 * (clusters[-1] + z)
    return clusters


def extract_story_elevations(
    model: UsmModel,
    tol: float = 0.05,
) -> list[tuple[str, float]]:
    """Return sorted ``(story_name, elevation_m)`` pairs for story-based models.

    Returns ``[]`` for space structures without a floor/story concept. For building
    models, prefers ``results.story_drifts`` when available and falls back to clustering
    column / wall / slab elevations before general node elevations.
    """
    if not has_story_concept(model):
        return []

    if model.stories:
        return [
            (s.name, float(s.top_z))
            for s in sorted(model.stories, key=lambda x: (x.bottom_z, x.no))
        ]

    story_z: dict[str, float] = {}
    if model.results is not None:
        for drift_rows in model.results.story_drifts.values():
            for row in drift_rows:
                if row.story and row.story not in story_z:
                    story_z[row.story] = float(row.z)
    if story_z and (
        len(story_z) == 1
        or any(abs(z) > tol for z in story_z.values())
    ):
        return sorted(story_z.items(), key=lambda item: item[1])

    if not model.nodes:
        return []

    node_map = {n.id: n for n in model.nodes}
    anchor_ids: set[str] = set()
    for m in model.members:
        if (m.role or "").strip().lower() == "column":
            anchor_ids.add(m.i_node)
            anchor_ids.add(m.j_node)
    for a in model.areas:
        if (a.type or "").strip().lower() in ("wall", "slab"):
            anchor_ids.update(a.node_ids)

    all_clusters = _cluster_story_zs([float(n.xyz[2]) for n in model.nodes], tol)
    anchor_zs = [float(node_map[nid].xyz[2]) for nid in anchor_ids if nid in node_map]
    anchor_clusters = _cluster_story_zs(anchor_zs, tol) if anchor_zs else []

    if anchor_clusters and (len(anchor_clusters) >= 2 or len(all_clusters) < 2):
        clusters = anchor_clusters
    else:
        clusters = all_clusters

    if len(clusters) > 1:
        positive = [z for z in clusters if z > clusters[0] + tol]
        return [(f"Story{i}", z) for i, z in enumerate(positive, start=1)]
    return [("Level1", clusters[0])]


def _cluster_1d(values: list[float], tol: float = 0.05) -> list[float]:
    if not values:
        return []
    ordered = sorted(values)
    clusters: list[float] = []
    for v in ordered:
        if not clusters or abs(v - clusters[-1]) > tol:
            clusters.append(v)
        else:
            clusters[-1] = 0.5 * (clusters[-1] + v)
    return clusters


def extract_grid_axes(
    model: UsmModel,
    tol: float = 0.05,
    max_axes: int = 40,
) -> tuple[list[float], list[float]]:
    """Cluster distinct X and Y grid coordinates (preferring column/support nodes)."""
    node_map = {n.id: n for n in model.nodes}
    anchor_ids: set[str] = set()
    for m in model.members:
        if m.role.lower() == "column":
            anchor_ids.add(m.i_node)
            anchor_ids.add(m.j_node)
    for n in model.nodes:
        if any(n.restraint):
            anchor_ids.add(n.id)

    nodes = [node_map[nid] for nid in anchor_ids if nid in node_map] or list(model.nodes)
    xs = _cluster_1d([float(n.xyz[0]) for n in nodes], tol=tol)
    ys = _cluster_1d([float(n.xyz[1]) for n in nodes], tol=tol)
    if len(xs) > max_axes:
        step = max(1, len(xs) // max_axes)
        xs = xs[::step]
    if len(ys) > max_axes:
        step = max(1, len(ys) // max_axes)
        ys = ys[::step]
    return xs, ys


def _match_elevation_name(
    z: float,
    story_elevations: list[tuple[str, float]],
    tol: float = 0.2,
) -> str:
    best_name = ""
    best_dist = tol
    for name, elev in story_elevations:
        dist = abs(z - elev)
        if dist <= best_dist:
            best_dist = dist
            best_name = name
    return best_name


def infer_member_story(
    member: Member,
    node_map: dict[str, Node],
    story_elevations: list[tuple[str, float]],
    tol: float = 0.2,
) -> str:
    """Infer the story label of a frame member from top-end elevation or group."""
    ni = node_map.get(member.i_node)
    nj = node_map.get(member.j_node)
    if ni is not None and nj is not None and story_elevations:
        top_z = max(float(ni.xyz[2]), float(nj.xyz[2]))
        matched = _match_elevation_name(top_z, story_elevations, tol=tol)
        if matched:
            return matched

    grp = (member.group or "").strip()
    if grp:
        for name, _ in story_elevations:
            if name.lower() == grp.lower():
                return name
        if grp.lower().startswith("story"):
            return grp
    return ""


def infer_area_story(
    area: Area,
    node_map: dict[str, Node],
    story_elevations: list[tuple[str, float]],
    tol: float = 0.2,
) -> str:
    """Infer the story label of a shell area from the maximum Z of its boundary nodes."""
    zs = [float(node_map[nid].xyz[2]) for nid in area.node_ids if nid in node_map]
    if not zs or not story_elevations:
        return ""
    return _match_elevation_name(max(zs), story_elevations, tol=tol)


def _point_in_clip_box(
    x: float,
    y: float,
    z: float,
    clip_box: tuple[float, float, float, float, float, float],
    tol: float = 1e-6,
) -> bool:
    xmin, xmax, ymin, ymax, zmin, zmax = clip_box
    return (
        (xmin - tol) <= x <= (xmax + tol)
        and (ymin - tol) <= y <= (ymax + tol)
        and (zmin - tol) <= z <= (zmax + tol)
    )


def filter_members(
    model: UsmModel,
    flt: ViewerFilter | None = None,
    story_elevations: list[tuple[str, float]] | None = None,
) -> list[Member]:
    """Return members matching ``flt`` (empty criteria mean include all)."""
    if flt is None:
        return list(model.members)

    story_set = {s.lower() for s in flt.stories}
    group_set = {g.lower() for g in flt.groups}
    role_set = {r.lower() for r in flt.roles}
    sec_set = set(flt.section_ids)
    id_set = set(flt.member_ids)
    hidden_set = set(flt.hidden_member_ids)
    clip_box = flt.clip_box

    if not (story_set or group_set or role_set or sec_set or id_set or hidden_set or clip_box is not None):
        return list(model.members)

    elevations = story_elevations if story_elevations is not None else extract_story_elevations(model)
    node_map = {n.id: n for n in model.nodes}

    selected: list[Member] = []
    for m in model.members:
        if m.id in hidden_set:
            continue
        if id_set and m.id not in id_set:
            continue
        if role_set and m.role.lower() not in role_set:
            continue
        if sec_set and m.section_id not in sec_set:
            continue
        if story_set:
            st = infer_member_story(m, node_map, elevations).lower()
            if st not in story_set:
                continue
        if group_set:
            if infer_member_group(m).lower() not in group_set:
                continue
        if clip_box is not None:
            ni = node_map.get(m.i_node)
            nj = node_map.get(m.j_node)
            if ni is not None and nj is not None:
                mx = 0.5 * (float(ni.xyz[0]) + float(nj.xyz[0]))
                my = 0.5 * (float(ni.xyz[1]) + float(nj.xyz[1]))
                mz = 0.5 * (float(ni.xyz[2]) + float(nj.xyz[2]))
                if not _point_in_clip_box(mx, my, mz, clip_box):
                    z_top = max(float(ni.xyz[2]), float(nj.xyz[2]))
                    cx0, cx1, cy0, cy1, cz0, cz1 = clip_box
                    col_top_hit = (
                        m.role.lower() == "column"
                        and cx0 <= mx <= cx1
                        and cy0 <= my <= cy1
                        and cz0 <= z_top <= cz1
                    )
                    if not col_top_hit:
                        continue
        selected.append(m)
    return selected


def filter_areas(
    model: UsmModel,
    flt: ViewerFilter | None = None,
    story_elevations: list[tuple[str, float]] | None = None,
) -> list[Area]:
    """Return area elements matching ``flt`` (empty criteria mean include all)."""
    if flt is None:
        return list(model.areas)

    story_set = {s.lower() for s in flt.stories}
    role_set = {r.lower() for r in flt.roles}
    sec_set = set(flt.section_ids)
    id_set = set(flt.area_ids)
    hidden_set = set(flt.hidden_area_ids)
    clip_box = flt.clip_box

    if not (story_set or role_set or sec_set or id_set or hidden_set or clip_box is not None):
        return list(model.areas)

    elevations = story_elevations if story_elevations is not None else extract_story_elevations(model)
    node_map = {n.id: n for n in model.nodes}

    selected: list[Area] = []
    for a in model.areas:
        if a.id in hidden_set:
            continue
        if id_set and a.id not in id_set:
            continue
        if role_set and a.type.lower() not in role_set:
            continue
        if sec_set and a.section_id not in sec_set:
            continue
        if story_set:
            st = infer_area_story(a, node_map, elevations).lower()
            if st not in story_set:
                continue
        if clip_box is not None:
            pts = [node_map[nid].xyz for nid in a.node_ids if nid in node_map]
            if pts:
                cx = sum(float(p[0]) for p in pts) / len(pts)
                cy = sum(float(p[1]) for p in pts) / len(pts)
                cz = sum(float(p[2]) for p in pts) / len(pts)
                if not _point_in_clip_box(cx, cy, cz, clip_box):
                    continue
        selected.append(a)
    return selected


GOVERNING_CASE_KEY = "__GOVERNING__"
"""Sentinel case key representing the worst-case envelope across all combinations/cases."""


def available_cases(model: UsmModel) -> list[str]:
    """Collect distinct result/load case names in a stable deterministic order."""
    ordered: list[str] = []
    seen: set[str] = set()

    def _add(name: str) -> None:
        if name and name not in seen:
            seen.add(name)
            ordered.append(name)

    results = model.results
    if results is not None:
        for key in results.node_displacements:
            _add(key)
        for key in results.member_forces:
            _add(key)
        for key in results.story_drifts:
            _add(key)
        for key in results.base_reactions:
            _add(key)
    for combo in model.combinations:
        _add(combo.id)
    for lp in model.load_patterns:
        _add(lp.id)
    return ordered


def resolve_default_case(model: UsmModel, requested: str = "") -> str:
    """Resolve an active result/load case, preferring governing ULS combinations over wind."""
    cases = available_cases(model)
    if requested == GOVERNING_CASE_KEY and cases:
        return GOVERNING_CASE_KEY
    if requested and requested in cases:
        return requested

    result_cases = (
        list(
            dict.fromkeys(
                list(model.results.node_displacements.keys())
                + list(model.results.member_forces.keys())
            )
        )
        if model.results is not None
        else []
    )
    if requested and requested in result_cases:
        return requested

    pool = result_cases or cases
    # Prefer ETABS steel/concrete design governing combo when present in result cases.
    if model.results is not None:
        if model.results.steel_design:
            best = max(model.results.steel_design.values(), key=lambda r: float(r.pmm_ratio))
            if best.pmm_combo and best.pmm_combo in pool:
                return best.pmm_combo
        if model.results.concrete_design:
            best_rc = max(
                model.results.concrete_design.values(),
                key=lambda r: max(float(r.as_top_cm2), float(r.as_bot_cm2), float(r.as_col_cm2)),
            )
            if best_rc.governing_combo and best_rc.governing_combo in pool:
                return best_rc.governing_combo

    combo_ids = [c.id for c in model.combinations if c.id in pool]
    uls_combos = [cid for cid in combo_ids if cid.upper().startswith(("ULS", "ENV", "COMB", "LRFD"))]
    if uls_combos:
        preferred_uls = (
            "ULS_1.3D_1.5L",
            "ULS_1.3D_1.05L_1.5W",
            "ULS_1.3D_1.05L_1.5WX",
            "ULS_1.3D_1.05L_1.5WY",
            "ULS_1.3D_1.5W",
        )
        for cand in preferred_uls:
            if cand in uls_combos:
                return cand
        return uls_combos[0]
    if combo_ids:
        return combo_ids[0]

    preferred = (
        "ULS_1.3D_1.5L",
        "ULS_1.3D_1.5W",
        "SLS_1.0D_1.0L",
        "SLS_1.0D_1.0W",
        "DEAD",
        "LIVE",
        "WIND_X",
    )
    for candidate in preferred:
        if candidate in pool:
            return candidate
    return pool[0] if pool else ""


def compute_model_bounds(model: UsmModel) -> tuple[float, float, float, float, float, float]:
    """Return ``(xmin, xmax, ymin, ymax, zmin, zmax)`` across all model nodes."""
    if not model.nodes:
        return (0.0, 1.0, 0.0, 1.0, 0.0, 1.0)
    xs = [float(n.xyz[0]) for n in model.nodes]
    ys = [float(n.xyz[1]) for n in model.nodes]
    zs = [float(n.xyz[2]) for n in model.nodes]
    return (min(xs), max(xs), min(ys), max(ys), min(zs), max(zs))


def model_characteristic_span(bounds: tuple[float, float, float, float, float, float]) -> float:
    """Return the bounding-box diagonal (or ``1.0`` for degenerate single-point models)."""
    dx = bounds[1] - bounds[0]
    dy = bounds[3] - bounds[2]
    dz = bounds[5] - bounds[4]
    span = (dx * dx + dy * dy + dz * dz) ** 0.5
    return span if span > 1e-6 else 1.0


_NAMED_CSS_COLORS: dict[str, str] = {
    "white": "#ffffff",
    "black": "#000000",
    "gray": "#808080",
    "grey": "#808080",
    "lightgray": "#d3d3d3",
    "lightgrey": "#d3d3d3",
    "darkgray": "#404040",
    "darkgrey": "#404040",
    "navy": "#0b192c",
    "blue": "#1d4ed8",
    "silver": "#c0c0c0",
}

BACKGROUND_PRESETS: dict[str, str] = {
    "dark": "#11161f",
    "white": "#ffffff",
    "light": "#f1f5f9",
    "slate": "#1e293b",
    "black": "#000000",
    "cad_blue": "#0b192c",
}


def resolve_background_color(color: str | None) -> str:
    """Resolve a preset name or CSS hex string to a normalized ``#rrggbb`` color."""
    raw = (color or "").strip().lower()
    if not raw:
        return BACKGROUND_PRESETS["dark"]
    if raw in BACKGROUND_PRESETS:
        return BACKGROUND_PRESETS[raw]
    if raw in _NAMED_CSS_COLORS:
        return _NAMED_CSS_COLORS[raw]

    hex_part = raw[1:] if raw.startswith("#") else raw
    if len(hex_part) == 3 and all(ch in "0123456789abcdef" for ch in hex_part):
        expanded = "".join(ch * 2 for ch in hex_part)
        return f"#{expanded}"
    if len(hex_part) == 6 and all(ch in "0123456789abcdef" for ch in hex_part):
        return f"#{hex_part}"
    return raw


def parse_hex_rgb(color: str | None) -> tuple[int, int, int]:
    """Parse a preset or hex color into ``(r, g, b)`` integers in ``[0, 255]``."""
    resolved = resolve_background_color(color)
    if resolved.startswith("#") and len(resolved) == 7:
        try:
            return (
                int(resolved[1:3], 16),
                int(resolved[3:5], 16),
                int(resolved[5:7], 16),
            )
        except ValueError:
            pass
    return (17, 22, 31)


def is_light_background(color: str | None) -> bool:
    """Return ``True`` when the resolved background color has high luminance."""
    r, g, b = parse_hex_rgb(color)
    luminance = (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255.0
    return luminance >= 0.55


__all__ = [
    "BACKGROUND_PRESETS",
    "CameraPreset",
    "DisplayOptions",
    "ForceComponent",
    "GOVERNING_CASE_KEY",
    "PickEvent",
    "SceneBuildResult",
    "ViewerFilter",
    "ViewerMode",
    "VisualStyle",
    "available_cases",
    "compute_model_bounds",
    "extract_member_groups",
    "extract_story_elevations",
    "filter_areas",
    "filter_members",
    "has_story_concept",
    "infer_area_story",
    "infer_member_group",
    "infer_member_story",
    "is_light_background",
    "model_characteristic_span",
    "parse_hex_rgb",
    "resolve_background_color",
    "resolve_default_case",
]
