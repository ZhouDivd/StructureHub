"""Vectorized PyVista scene assembly across all 5 StructAI viewer modes."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from typing import Any

import numpy as np

from structai.usm import UsmModel
from structai.viewer.diagrams import (
    FORCE_UNITS,
    build_force_diagrams,
    compute_member_utilization,
    is_steel_member,
)
from structai.viewer.glyphs import (
    build_load_labels,
    build_loads_glyphs,
    build_local_axes_glyphs,
    build_nodes_cloud,
    build_supports_glyphs,
)
from structai.viewer.mesh_builders import (
    AREA_TYPE_CODES,
    ROLE_CODES,
    build_areas_mesh,
    build_extruded_members_mesh,
    build_member_lines_mesh,
    hermite_deformed_curve,
    split_extruded_mesh_by_material,
)
from structai.viewer.modal_utils import (
    _lookup_modal_displacements,
    _safe_resolve_case,
    _safe_story_elevations,
    _synthesize_modal_displacements,
    compute_modal_factors,
)
from structai.viewer.state import (
    GOVERNING_CASE_KEY,
    DisplayOptions,
    SceneBuildResult,
    ViewerFilter,
    ViewerMode,
    VisualStyle,
    compute_model_bounds,
    filter_areas,
    filter_members,
    infer_member_group,
    infer_member_story,
    model_characteristic_span,
)


@dataclass(slots=True)
class _CachedModelGeometry:
    member_lines: Any | None
    member_solids: Any | None
    member_solids_by_material: dict[str, Any]
    area_surface: Any | None


class SceneGeometryCache:
    """Bounded LRU cache of base model geometry datasets keyed by model and view params."""

    def __init__(self, max_entries: int = 6) -> None:
        self._max_entries = max(0, int(max_entries))
        self._entries: OrderedDict[Any, _CachedModelGeometry] = OrderedDict()

    @property
    def max_entries(self) -> int:
        return self._max_entries

    def get(self, key: Any) -> _CachedModelGeometry | None:
        if self._max_entries <= 0:
            return None
        entry = self._entries.get(key)
        if entry is None:
            return None
        self._entries.move_to_end(key)
        return entry

    def put(self, key: Any, value: _CachedModelGeometry) -> None:
        if self._max_entries <= 0:
            return
        if key in self._entries:
            self._entries.move_to_end(key)
        self._entries[key] = value
        while len(self._entries) > self._max_entries:
            self._entries.popitem(last=False)

    def clear(self) -> None:
        self._entries.clear()

    def __len__(self) -> int:
        return len(self._entries)


_DEFAULT_GEOMETRY_CACHE = SceneGeometryCache(max_entries=6)


def clear_scene_geometry_cache() -> None:
    """Clear the default module-level ``SceneGeometryCache``."""
    _DEFAULT_GEOMETRY_CACHE.clear()


def _build_model_geometry_cache_key(
    model: UsmModel,
    flt: ViewerFilter | None,
    effective_detail: str,
    build_solids: bool,
    build_areas: bool,
    extrude_areas: bool,
) -> tuple[Any, ...]:
    sections_fp = tuple(
        (
            s.id,
            s.shape,
            s.material_id,
            tuple(sorted((k, round(float(v), 6)) for k, v in s.dims.items())),
        )
        for s in model.sections
    )
    nodes_fp = tuple(
        (n.id, round(float(n.xyz[0]), 5), round(float(n.xyz[1]), 5), round(float(n.xyz[2]), 5))
        for n in model.nodes
    )
    members_fp = tuple(
        (
            m.id,
            m.i_node,
            m.j_node,
            m.section_id,
            m.role,
            round(float(m.beta), 4),
            int(m.cardinal_point),
            tuple(round(float(v), 5) for v in m.offset_local),
        )
        for m in model.members
    )
    areas_fp = tuple(
        (
            a.id,
            a.type,
            round(float(a.thickness), 5),
            a.section_id,
            a.material_id,
            tuple(a.node_ids),
        )
        for a in model.areas
    )
    materials_fp = tuple((mat.id, mat.type) for mat in model.materials)
    model_fp = (
        sections_fp,
        nodes_fp,
        members_fp,
        areas_fp,
        materials_fp,
    )
    view_fp = (
        flt.model_dump_json() if flt is not None else "",
        effective_detail,
        build_solids,
        build_areas,
        extrude_areas,
    )
    return (model_fp, view_fp)


def _copy_dataset_with_member_scalar(
    ds: Any | None,
    scalar_arr: np.ndarray,
    scalar_key: str,
) -> Any | None:
    if ds is None:
        return None
    copied = ds.copy(deep=False)
    if scalar_key and "member_index" in copied.cell_data and len(scalar_arr) > 0:
        mem_idx = np.asarray(copied.cell_data["member_index"], dtype=np.intp)
        copied.cell_data[scalar_key] = scalar_arr[mem_idx]
    return copied


def build_scene(
    model: UsmModel,
    options: DisplayOptions | None = None,
    flt: ViewerFilter | None = None,
    *,
    geometry_cache: SceneGeometryCache | None = None,
) -> SceneBuildResult:
    """Assemble PyVista datasets and scalar metadata for the active viewer mode."""
    opts = options or DisplayOptions()
    elevations = _safe_story_elevations(model)
    node_map = {n.id: n for n in model.nodes}
    section_map = {s.id: s for s in model.sections}
    material_map = {m.id: m for m in model.materials}

    bounds = compute_model_bounds(model)
    span = model_characteristic_span(bounds)

    members = [
        m
        for m in filter_members(model, flt, story_elevations=elevations)
        if m.i_node in node_map and m.j_node in node_map
    ]
    areas = [
        a
        for a in filter_areas(model, flt, story_elevations=elevations)
        if all(nid in node_map for nid in a.node_ids)
    ]
    member_id_to_index = {m.id: i for i, m in enumerate(members)}
    color_by_val = getattr(getattr(opts, "color_by", None), "value", str(getattr(opts, "color_by", "role")))
    supports_governing = opts.mode in (
        ViewerMode.UTILIZATION,
        ViewerMode.FORCE_DIAGRAM,
    ) or (opts.mode == ViewerMode.MODEL and color_by_val == "dc_band")
    if opts.case_name == GOVERNING_CASE_KEY and supports_governing:
        case_used = GOVERNING_CASE_KEY
    else:
        req = "" if opts.case_name == GOVERNING_CASE_KEY else opts.case_name
        case_used = _safe_resolve_case(model, req)

    result = SceneBuildResult(
        member_ids_rendered=[m.id for m in members],
        area_ids_rendered=[a.id for a in areas],
        node_ids_rendered=[n.id for n in model.nodes],
        case_used=case_used,
    )

    displaced_positions: dict[str, np.ndarray] | None = None
    use_extruded_contour = opts.show_extruded_sections and not opts.single_line_contours
    cache_hit = False
    active_cache = _DEFAULT_GEOMETRY_CACHE if geometry_cache is None else geometry_cache

    if opts.mode == ViewerMode.MODEL:
        color_by = getattr(opts, "color_by", None)
        color_by_val = getattr(color_by, "value", str(color_by or "role"))

        if color_by_val == "role":
            scalar_arr = np.asarray(
                [float(ROLE_CODES.get(m.role.lower(), 4)) for m in members],
                dtype=np.float32,
            )
            scalar_key = "role_code"
            result.scalar_name = scalar_key
            result.scalar_title = "Section Role"
            result.scalar_range = (0.0, 4.0)
        elif color_by_val == "dc_band":
            dc_bands = [
                ("< 0.50", "#16a34a"),
                ("0.50 - 0.75", "#65a30d"),
                ("0.75 - 0.90", "#eab308"),
                ("0.90 - 1.00", "#f97316"),
                ("> 1.00", "#dc2626"),
            ]
            codes: list[float] = []
            has_non_steel = False
            for m in members:
                if not is_steel_member(m, section_map, material_map):
                    has_non_steel = True
                    codes.append(5.0)
                    continue
                dc = compute_member_utilization(
                    model,
                    m,
                    case_used,
                    section_map=section_map,
                    material_map=material_map,
                )
                if dc < 0.50:
                    codes.append(0.0)
                elif dc < 0.75:
                    codes.append(1.0)
                elif dc < 0.90:
                    codes.append(2.0)
                elif dc <= 1.00:
                    codes.append(3.0)
                else:
                    codes.append(4.0)
            if has_non_steel:
                dc_bands.append(("混凝土 (不验算)", "#94a3b8"))
            scalar_arr = np.asarray(codes, dtype=np.float32)
            scalar_key = "category_code"
            result.scalar_name = scalar_key
            result.scalar_title = "D/C Band"
            result.scalar_range = (0.0, float(len(dc_bands) - 1))
            result.categorical_entries = list(dc_bands)
        else:
            palette = (
                "#2563eb",
                "#ea580c",
                "#16a34a",
                "#9333ea",
                "#0891b2",
                "#dc2626",
                "#ca8a04",
                "#db2777",
                "#4f46e5",
                "#059669",
                "#d97706",
                "#64748b",
            )
            labels: list[str] = []
            has_stories = bool(elevations)
            for m in members:
                if color_by_val == "section":
                    lbl = m.section_id or "Unknown"
                elif color_by_val == "material":
                    sec = section_map.get(m.section_id)
                    lbl = (sec.material_id if sec is not None else "") or "Unknown"
                elif has_stories:
                    lbl = infer_member_story(m, node_map, elevations) or "Base/Other"
                else:
                    lbl = infer_member_group(m)
                labels.append(lbl)
            unique_labels = list(dict.fromkeys(labels)) or ["Default"]
            label_to_idx = {lbl: i for i, lbl in enumerate(unique_labels)}
            scalar_arr = np.asarray(
                [float(label_to_idx[lbl]) for lbl in labels],
                dtype=np.float32,
            )
            scalar_key = "category_code"
            title_map = {
                "section": "Section",
                "material": "Material",
                "story": "Story" if has_stories else "Group",
            }
            result.scalar_name = scalar_key
            result.scalar_title = title_map.get(color_by_val, "Attribute")
            result.scalar_range = (0.0, float(max(len(unique_labels) - 1, 1)))
            result.categorical_entries = [
                (lbl, palette[i % len(palette)]) for i, lbl in enumerate(unique_labels)
            ]

        raw_style = getattr(opts, "visual_style", VisualStyle.SHADED)
        if isinstance(raw_style, VisualStyle):
            visual_style = raw_style
        else:
            try:
                visual_style = VisualStyle(str(raw_style))
            except ValueError:
                visual_style = VisualStyle.SHADED

        detail_level = str(getattr(opts, "detail_level", "auto") or "auto").strip().lower()
        if detail_level not in ("auto", "coarse", "fine"):
            detail_level = "auto"
        effective_detail = (
            "fine"
            if (detail_level == "fine" or (detail_level == "auto" and len(members) < 15000))
            else "coarse"
        )
        result.effective_detail_level = effective_detail

        build_areas = bool(opts.show_areas)
        if visual_style == VisualStyle.WIREFRAME:
            build_solids = False
            extrude_areas = False
        else:
            build_solids = bool(opts.show_extruded_sections)
            extrude_areas = bool(getattr(opts, "extrude_areas", True)) and len(areas) <= 8000

        cache_key = _build_model_geometry_cache_key(
            model,
            flt,
            effective_detail,
            build_solids,
            build_areas,
            extrude_areas,
        )
        cached_geom = active_cache.get(cache_key)
        if cached_geom is not None:
            cache_hit = True
            result.member_lines = _copy_dataset_with_member_scalar(
                cached_geom.member_lines,
                scalar_arr,
                scalar_key,
            )
            result.member_solids = _copy_dataset_with_member_scalar(
                cached_geom.member_solids,
                scalar_arr,
                scalar_key,
            )
            result.member_solids_by_material = {
                mat_key: _copy_dataset_with_member_scalar(sub_ds, scalar_arr, scalar_key)
                for mat_key, sub_ds in cached_geom.member_solids_by_material.items()
            }
            result.area_surface = (
                cached_geom.area_surface.copy(deep=False)
                if cached_geom.area_surface is not None
                else None
            )
        else:
            member_lines = build_member_lines_mesh(
                members,
                node_map,
                scalar_per_member=scalar_arr,
                scalar_name=scalar_key,
            )
            member_solids = None
            member_solids_by_material: dict[str, Any] = {}
            if build_solids:
                member_solids = build_extruded_members_mesh(
                    members,
                    node_map,
                    section_map,
                    scalar_values=scalar_arr,
                    scalar_name=scalar_key,
                    material_map=material_map,
                    detail_level=detail_level,
                )
                member_solids_by_material = split_extruded_mesh_by_material(member_solids)
            area_surface = (
                build_areas_mesh(areas, node_map, extrude_thickness=extrude_areas)
                if build_areas
                else None
            )
            active_cache.put(
                cache_key,
                _CachedModelGeometry(
                    member_lines=(
                        member_lines.copy(deep=False) if member_lines is not None else None
                    ),
                    member_solids=(
                        member_solids.copy(deep=False) if member_solids is not None else None
                    ),
                    member_solids_by_material={
                        k: v.copy(deep=False) for k, v in member_solids_by_material.items()
                    },
                    area_surface=(
                        area_surface.copy(deep=False) if area_surface is not None else None
                    ),
                ),
            )
            result.member_lines = member_lines
            result.member_solids = member_solids
            result.member_solids_by_material = member_solids_by_material
            result.area_surface = area_surface

    elif opts.mode == ViewerMode.DEFORMED:
        raw_disp = (
            model.results.node_displacements.get(case_used, {})
            if model.results is not None and case_used
            else {}
        )
        disp_vectors: dict[str, tuple[np.ndarray, np.ndarray]] = {}
        disp_mm_map: dict[str, float] = {}
        max_disp_m = 0.0
        for nid, d in raw_disp.items():
            u = np.array([d.u1, d.u2, d.u3], dtype=np.float64)
            r = np.array([d.r1, d.r2, d.r3], dtype=np.float64)
            mag = float(np.linalg.norm(u))
            max_disp_m = max(max_disp_m, mag)
            disp_vectors[nid] = (u, r)
            disp_mm_map[nid] = mag * 1000.0

        auto_scale = (
            (0.06 * span) / max(max_disp_m, 1e-9) if max_disp_m > 1e-12 else 1.0
        ) if opts.scale_factor is None else float(opts.scale_factor)
        auto_scale = auto_scale * float(getattr(opts, "animation_factor", 1.0))

        zero3 = np.zeros(3, dtype=np.float64)
        displaced_positions = {
            n.id: np.asarray(n.xyz, dtype=np.float64) + auto_scale * disp_vectors.get(n.id, (zero3, zero3))[0]
            for n in model.nodes
        }

        max_disp_mm = max_disp_m * 1000.0
        result.auto_scale_used = auto_scale
        result.max_displacement_mm = max_disp_mm
        result.scalar_name = "disp_mm"
        result.scalar_title = "Disp (mm)"
        result.scalar_range = (0.0, max(max_disp_mm, 1e-6))

        result.member_lines = build_member_lines_mesh(
            members,
            node_map,
            displaced_vectors=disp_vectors,
            scale=auto_scale,
            n_pts=9,
            scalar_per_node=disp_mm_map,
            scalar_name="disp_mm",
        )
        if use_extruded_contour:
            mem_disp = np.asarray(
                [max(disp_mm_map.get(m.i_node, 0.0), disp_mm_map.get(m.j_node, 0.0)) for m in members],
                dtype=np.float32,
            )
            result.member_solids = build_extruded_members_mesh(
                members,
                node_map,
                section_map,
                displaced_positions=displaced_positions,
                scalar_values=mem_disp,
                scalar_name="disp_mm",
            )
        if opts.show_undeformed_ghost:
            result.ghost_lines = build_member_lines_mesh(members, node_map)
        if opts.show_areas:
            result.area_surface = build_areas_mesh(
                areas,
                node_map,
                displaced_positions=displaced_positions,
                scalar_per_node=disp_mm_map,
                scalar_name="disp_mm",
            )

    elif opts.mode == ViewerMode.MODAL:
        k = max(1, int(opts.modal_index))
        modal_vectors = _lookup_modal_displacements(model, k)
        if modal_vectors is None:
            modal_vectors = _synthesize_modal_displacements(model.nodes, bounds, k)

        auto_scale = 0.06 * span if opts.scale_factor is None else float(opts.scale_factor)
        auto_scale = auto_scale * float(getattr(opts, "animation_factor", 1.0))
        zero3 = np.zeros(3, dtype=np.float64)
        amp_map: dict[str, float] = {
            n.id: float(np.linalg.norm(modal_vectors.get(n.id, (zero3, zero3))[0]))
            for n in model.nodes
        }
        displaced_positions = {
            n.id: (
                np.asarray(n.xyz, dtype=np.float64)
                + auto_scale * modal_vectors.get(n.id, (zero3, zero3))[0]
            )
            for n in model.nodes
        }

        result.auto_scale_used = auto_scale
        result.scalar_name = "mode_amp"
        result.scalar_title = f"Mode {k} Amp"
        result.scalar_range = (0.0, 1.0)

        result.member_lines = build_member_lines_mesh(
            members,
            node_map,
            displaced_vectors=modal_vectors,
            scale=auto_scale,
            n_pts=9,
            scalar_per_node=amp_map,
            scalar_name="mode_amp",
        )
        if use_extruded_contour:
            mem_amp = np.asarray(
                [max(amp_map.get(m.i_node, 0.0), amp_map.get(m.j_node, 0.0)) for m in members],
                dtype=np.float32,
            )
            result.member_solids = build_extruded_members_mesh(
                members,
                node_map,
                section_map,
                displaced_positions=displaced_positions,
                scalar_values=mem_amp,
                scalar_name="mode_amp",
            )
        if opts.show_undeformed_ghost:
            result.ghost_lines = build_member_lines_mesh(members, node_map)
        if opts.show_areas:
            result.area_surface = build_areas_mesh(
                areas,
                node_map,
                displaced_positions=displaced_positions,
                scalar_per_node=amp_map,
                scalar_name="mode_amp",
            )

    elif opts.mode == ViewerMode.FORCE_DIAGRAM:
        comp = opts.force_component
        comp_label, comp_unit = FORCE_UNITS[comp]
        diagram_mesh, diagram_outline, d_range, diagram_scale = build_force_diagrams(
            model,
            members,
            member_id_to_index,
            case_used,
            comp,
            scale=opts.diagram_scale,
            span=span,
        )
        # When user sets manual relative scale_factor in Force Diagram mode (with diagram_scale unset),
        # apply it as an intuitive multiplier (e.g. 0.5x / 2.0x) on top of the auto diagram scale.
        if opts.diagram_scale is None and opts.scale_factor is not None and opts.scale_factor > 0.0:
            diagram_mesh, diagram_outline, d_range, diagram_scale = build_force_diagrams(
                model,
                members,
                member_id_to_index,
                case_used,
                comp,
                scale=diagram_scale * float(opts.scale_factor),
                span=span,
            )
        result.diagram_mesh = diagram_mesh
        result.diagram_outline = diagram_outline
        result.auto_scale_used = diagram_scale
        result.scalar_name = "force_value"
        result.scalar_title = f"{comp_label} ({comp_unit})"
        result.scalar_range = d_range
        result.member_lines = build_member_lines_mesh(members, node_map)
        if opts.show_areas:
            result.area_surface = build_areas_mesh(areas, node_map)

    elif opts.mode == ViewerMode.UTILIZATION:
        dc_ratios = np.asarray(
            [
                compute_member_utilization(
                    model,
                    m,
                    case_used,
                    section_map=section_map,
                    material_map=material_map,
                )
                if is_steel_member(m, section_map, material_map)
                else np.nan
                for m in members
            ],
            dtype=np.float32,
        )
        finite_dc = dc_ratios[np.isfinite(dc_ratios)]
        max_dc = float(np.max(finite_dc)) if len(finite_dc) > 0 else 1.0
        result.scalar_name = "dc_ratio"
        result.scalar_title = "D/C Ratio"
        result.scalar_range = (0.0, max(1.0, max_dc))
        result.member_lines = build_member_lines_mesh(
            members,
            node_map,
            scalar_per_member=dc_ratios,
            scalar_name="dc_ratio",
        )
        if use_extruded_contour:
            result.member_solids = build_extruded_members_mesh(
                members,
                node_map,
                section_map,
                scalar_values=dc_ratios,
                scalar_name="dc_ratio",
            )
        if opts.show_areas:
            result.area_surface = build_areas_mesh(areas, node_map)

    if opts.show_nodes:
        result.nodes_cloud = build_nodes_cloud(model.nodes, displaced_positions)
    if opts.show_supports:
        result.supports_glyphs = build_supports_glyphs(model.nodes, span, displaced_positions)
    if opts.show_loads:
        vis_mids = {m.id for m in members}
        vis_aids = {a.id for a in areas}
        vis_nids = (
            {m.i_node for m in members}
            | {m.j_node for m in members}
            | {nid for a in areas for nid in a.node_ids}
        )
        result.loads_glyphs = build_loads_glyphs(
            model,
            span,
            visible_member_ids=vis_mids,
            visible_area_ids=vis_aids,
            visible_node_ids=vis_nids,
        )
        load_pos, load_texts = build_load_labels(
            model,
            visible_member_ids=vis_mids,
            visible_area_ids=vis_aids,
            visible_node_ids=vis_nids,
        )
        result.load_label_positions = load_pos
        result.load_label_texts = load_texts
    if opts.show_local_axes:
        result.local_axes_glyphs = build_local_axes_glyphs(members, node_map, span)

    result.stats = {
        "member_count": len(members),
        "area_count": len(areas),
        "node_count": len(model.nodes),
        "span_m": span,
        "modal_index": opts.modal_index,
        "force_component": opts.force_component.value,
        "single_line_contours": opts.single_line_contours,
        "cache_hit": cache_hit,
    }
    return result


__all__ = [
    "AREA_TYPE_CODES",
    "FORCE_UNITS",
    "ROLE_CODES",
    "SceneGeometryCache",
    "build_areas_mesh",
    "build_extruded_members_mesh",
    "build_member_lines_mesh",
    "build_scene",
    "clear_scene_geometry_cache",
    "compute_member_utilization",
    "compute_modal_factors",
    "hermite_deformed_curve",
]
