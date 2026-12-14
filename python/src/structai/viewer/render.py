"""VTK/PyVista scene population, camera presets, CJK banner overlay, and offscreen export."""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from structai.usm import UsmModel
from structai.viewer.banner_utils import (
    find_cjk_font_path,
    overlay_chinese_banner,
)
from structai.viewer.legend import (
    DIVERGING_SCALARS,
    role_colormap,
    symmetric_range,
    utilization_colormap,
)
from structai.viewer.offscreen_export import (
    render_deformed_animation,
    render_multiview_grid,
    render_snapshot,
)
from structai.viewer.state import (
    CameraPreset,
    DisplayOptions,
    SceneBuildResult,
    ViewerMode,
    VisualStyle,
    compute_model_bounds,
    is_light_background,
    model_characteristic_span,
    resolve_background_color,
)
from structai.viewer.themes import ARCHITECTURAL_PALETTE

try:
    from structai.viewer.scene import build_scene
except ImportError:  # pragma: no cover - allows unit tests when scene.py is built concurrently
    build_scene = None  # type: ignore[assignment]


def _get_build_scene() -> Any:
    if build_scene is not None:
        return build_scene
    from structai.viewer.scene import build_scene as imported_build_scene

    return imported_build_scene


def apply_camera_preset(
    plotter: Any,
    preset: CameraPreset,
    bounds: tuple[float, float, float, float, float, float],
) -> None:
    """Position the VTK camera for a standard engineering preset and frame ``bounds``."""
    cx = 0.5 * (bounds[0] + bounds[1])
    cy = 0.5 * (bounds[2] + bounds[3])
    cz = 0.5 * (bounds[4] + bounds[5])
    span = model_characteristic_span(bounds)
    dist = max(span * 1.8, 1.0)
    focal = (cx, cy, cz)

    if preset == CameraPreset.TOP:
        pos = (cx, cy, cz + dist)
        view_up = (0.0, 1.0, 0.0)
    elif preset == CameraPreset.FRONT:
        pos = (cx, cy + dist, cz)
        view_up = (0.0, 0.0, 1.0)
    elif preset == CameraPreset.RIGHT:
        pos = (cx + dist, cy, cz)
        view_up = (0.0, 0.0, 1.0)
    else:
        norm = math.sqrt(1.0 + 1.0 + 0.75 * 0.75)
        pos = (
            cx + dist / norm,
            cy - dist / norm,
            cz + 0.75 * dist / norm,
        )
        view_up = (0.0, 0.0, 1.0)

    plotter.camera_position = [pos, focal, view_up]
    plotter.reset_camera(bounds=bounds)


def _is_nonempty_dataset(dataset: Any) -> bool:
    return dataset is not None and (
        getattr(dataset, "n_points", 0) > 0 or getattr(dataset, "n_cells", 0) > 0
    )


def _has_scalar(dataset: Any, scalar_name: str) -> bool:
    if not scalar_name or dataset is None:
        return False
    return scalar_name in dataset.point_data or scalar_name in dataset.cell_data


def _shade_hex(hex_color: str, factor: float) -> str:
    """Lighten (factor > 0) or darken (factor < 0) a hex color."""
    raw = resolve_background_color(hex_color).lstrip("#")
    r, g, b = int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16)
    if factor >= 0:
        r = round(r + (255 - r) * factor)
        g = round(g + (255 - g) * factor)
        b = round(b + (255 - b) * factor)
    else:
        scale = 1.0 + factor
        r = round(r * scale)
        g = round(g * scale)
        b = round(b * scale)
    r = max(0, min(255, r))
    g = max(0, min(255, g))
    b = max(0, min(255, b))
    return f"#{r:02x}{g:02x}{b:02x}"


def apply_viewport_background(plotter: Any, color: str, *, gradient: bool = True) -> None:
    """Set solid or subtle vertical-gradient background on a PyVista plotter."""
    bg_hex = resolve_background_color(color)
    if gradient and bg_hex.lower() not in ("#ffffff", "#fff"):
        light_bg = is_light_background(bg_hex)
        top_hex = _shade_hex(bg_hex, -0.06 if light_bg else 0.18)
        try:
            plotter.set_background(bg_hex, top=top_hex)
            return
        except Exception:
            pass
    plotter.set_background(bg_hex)


def _select_colormap(scalar_name: str, mode: ViewerMode) -> Any:
    if scalar_name == "role_code":
        return role_colormap()
    if scalar_name == "dc_ratio":
        return utilization_colormap()
    if mode == ViewerMode.FORCE_DIAGRAM or scalar_name.lower() in DIVERGING_SCALARS:
        return "coolwarm"
    return "turbo"


def _apply_cmap_reverse(cmap: Any, reverse: bool) -> Any:
    if not reverse:
        return cmap
    if isinstance(cmap, str):
        return cmap[:-2] if cmap.endswith("_r") else f"{cmap}_r"
    if hasattr(cmap, "reversed"):
        return cmap.reversed()
    return cmap


def _normalize_clim(
    scalar_range: tuple[float, float], *, diverging: bool = False
) -> tuple[float, float] | None:
    lo, hi = float(scalar_range[0]), float(scalar_range[1])
    if not (math.isfinite(lo) and math.isfinite(hi)):
        return None
    if diverging:
        lo, hi = symmetric_range(lo, hi)
    if hi <= lo:
        return (lo, lo + max(abs(lo) * 1e-3, 1e-6))
    return (lo, hi)


_REALISTIC_MATERIAL_KWARGS: dict[str, dict[str, Any]] = {
    "concrete": {
        "color": ARCHITECTURAL_PALETTE["concrete"],
        "pbr": True,
        "smooth_shading": False,
        "metallic": 0.0,
        "roughness": 0.90,
        "edge_color": ARCHITECTURAL_PALETTE["edge_soft"],
    },
    "steel": {
        "color": ARCHITECTURAL_PALETTE["steel"],
        "pbr": True,
        "smooth_shading": False,
        "metallic": 0.38,
        "roughness": 0.42,
        "edge_color": ARCHITECTURAL_PALETTE["edge_dark"],
    },
    "other": {
        "color": ARCHITECTURAL_PALETTE["other"],
        "pbr": True,
        "smooth_shading": False,
        "metallic": 0.20,
        "roughness": 0.58,
        "edge_color": ARCHITECTURAL_PALETTE["edge_soft"],
    },
}

_SHADED_MATERIAL_KWARGS: dict[str, dict[str, Any]] = {
    "concrete": {
        "color": ARCHITECTURAL_PALETTE["concrete"],
        "ambient": 0.28,
        "diffuse": 0.82,
        "specular": 0.08,
        "edge_color": ARCHITECTURAL_PALETTE["edge_soft"],
    },
    "steel": {
        "color": ARCHITECTURAL_PALETTE["steel"],
        "ambient": 0.25,
        "diffuse": 0.76,
        "specular": 0.35,
        "specular_power": 25,
        "edge_color": ARCHITECTURAL_PALETTE["edge_dark"],
    },
    "other": {
        "color": ARCHITECTURAL_PALETTE["other"],
        "ambient": 0.26,
        "diffuse": 0.80,
        "specular": 0.18,
        "edge_color": ARCHITECTURAL_PALETTE["edge_soft"],
    },
}


def _configure_lighting(plotter: Any, *, architectural: bool) -> None:
    """Configure three-point camera lighting for architectural styles or restore headlight."""
    if not (hasattr(plotter, "remove_all_lights") and hasattr(plotter, "add_light")):
        return
    try:
        import pyvista as pv

        if architectural:
            plotter.remove_all_lights()
            lights = (
                ((1.2, 1.0, 1.5), 1.05, "#fffaf0"),
                ((-1.5, 0.4, 0.8), 0.65, "#dce8ff"),
                ((0.0, -1.2, 0.6), 0.40, "#ffffff"),
            )
            for pos, intensity, color in lights:
                plotter.add_light(
                    pv.Light(
                        position=pos,
                        intensity=intensity,
                        color=color,
                        light_type="camera light",
                    )
                )
            plotter._structai_arch_lights = True
        elif getattr(plotter, "_structai_arch_lights", False):
            plotter.remove_all_lights()
            plotter.add_light(pv.Light(light_type="headlight", intensity=0.95))
            plotter._structai_arch_lights = False
    except Exception:
        pass


def _apply_ssao(plotter: Any, *, enable: bool, span_m: float) -> None:
    """Enable or disable Screen Space Ambient Occlusion scaled to model span."""
    if enable and hasattr(plotter, "enable_ssao"):
        radius = max(0.35, min(2.5, span_m * 0.018))
        bias = max(0.01, min(0.08, radius * 0.04))
        try:
            plotter.enable_ssao(radius=radius, bias=bias)
        except Exception:
            pass
    elif hasattr(plotter, "disable_ssao"):
        try:
            plotter.disable_ssao()
        except Exception:
            pass


def _mark_static_mapper(actor: Any) -> None:
    """Enable VTK StaticOn on an actor's mapper for faster interactive camera orbits."""
    try:
        mapper = getattr(actor, "mapper", None)
        if mapper is not None and hasattr(mapper, "StaticOn"):
            mapper.StaticOn()
    except Exception:
        pass


def populate_plotter(
    plotter: Any,
    model: UsmModel,
    scene: SceneBuildResult,
    options: DisplayOptions,
    *,
    reset_camera: bool = True,
    interactive_lod: bool = False,
) -> dict[str, Any]:
    """Populate a PyVista plotter with all datasets from ``scene`` and return actors.

    No VTK scalar bar is created here: the colour legend is drawn by the image
    (Pillow) and Qt back-ends from :func:`resolve_legend_spec`, so exported figures
    and the live workbench share one layout and one number format.
    """
    if hasattr(plotter, "clear_actors"):
        plotter.clear_actors()
    else:
        plotter.clear()

    bg_hex = resolve_background_color(options.background_color)
    light_bg = is_light_background(bg_hex)
    apply_viewport_background(
        plotter,
        bg_hex,
        gradient=bool(getattr(options, "gradient_background", True)),
    )

    raw_style = getattr(options, "visual_style", VisualStyle.SHADED)
    try:
        visual_style = (
            raw_style if isinstance(raw_style, VisualStyle) else VisualStyle(raw_style)
        )
    except ValueError:
        visual_style = VisualStyle.SHADED

    is_model_mode = options.mode == ViewerMode.MODEL
    color_by = getattr(options, "color_by", None)
    color_by_val = getattr(color_by, "value", str(color_by or "role"))
    use_arch_style = is_model_mode and visual_style in (
        VisualStyle.HIDDEN_LINE,
        VisualStyle.SHADED,
        VisualStyle.REALISTIC,
    )
    _configure_lighting(plotter, architectural=use_arch_style)
    span_m = float((getattr(scene, "stats", None) or {}).get("span_m", 20.0) or 20.0)
    ssao_enabled = (
        use_arch_style
        and bool(getattr(options, "enable_ssao", True))
        and visual_style in (VisualStyle.HIDDEN_LINE, VisualStyle.REALISTIC)
        and not interactive_lod
    )
    _apply_ssao(plotter, enable=ssao_enabled, span_m=span_m)

    actors: dict[str, Any] = {}
    scalar_name = scene.scalar_name or ""
    cat_entries = getattr(scene, "categorical_entries", None) or []
    is_categorical = scalar_name == "role_code" or bool(cat_entries)
    diverging = scalar_name.lower() in DIVERGING_SCALARS or options.mode == ViewerMode.FORCE_DIAGRAM
    if cat_entries:
        from matplotlib.colors import ListedColormap

        cmap = ListedColormap([hex_c for _, hex_c in cat_entries], name="structai_category")
        clim = (-0.5, float(len(cat_entries)) - 0.5)
        surface_kwargs: dict[str, Any] = {"cmap": cmap, "n_colors": max(1, len(cat_entries))}
    else:
        clim = _normalize_clim(scene.scalar_range, diverging=diverging)
        cmap = _select_colormap(scalar_name, options.mode)
        cmap_override = str(getattr(options, "cmap_override", "") or "").strip()
        if cmap_override and not is_categorical:
            cmap = cmap_override
        cmap = _apply_cmap_reverse(
            cmap,
            bool(getattr(options, "cmap_reverse", False)) and not is_categorical,
        )
        if getattr(options, "clim_locked", False) and not is_categorical:
            c_lo = float(getattr(options, "clim_min", 0.0))
            c_hi = float(getattr(options, "clim_max", 1.0))
            if math.isfinite(c_lo) and math.isfinite(c_hi) and c_hi > c_lo:
                clim = (c_lo, c_hi)

        surface_kwargs = {"cmap": cmap}
        if not is_categorical:
            surface_kwargs["n_colors"] = max(2, min(256, int(getattr(options, "n_colors", 256))))
        if scalar_name == "dc_ratio":
            surface_kwargs["nan_color"] = "#cbd5e1" if light_bg else "#64748b"
    is_contour_mode = options.mode in (
        ViewerMode.DEFORMED,
        ViewerMode.MODAL,
        ViewerMode.UTILIZATION,
        ViewerMode.FORCE_DIAGRAM,
    )
    is_single_line = is_contour_mode and options.single_line_contours

    if _is_nonempty_dataset(scene.ghost_lines):
        actors["ghost"] = plotter.add_mesh(
            scene.ghost_lines,
            color="#94a3b8" if light_bg else "#64748b",
            opacity=0.55 if light_bg else (0.42 if is_single_line else 0.35),
            line_width=1.2,
            pickable=False,
            name="ghost_lines",
        )

    if _is_nonempty_dataset(scene.area_surface):
        if use_arch_style:
            area_op = 1.0 if options.area_opacity >= 0.45 else options.area_opacity
            area_edge = ARCHITECTURAL_PALETTE["edge_slab"]
            if visual_style == VisualStyle.HIDDEN_LINE:
                area_kwargs: dict[str, Any] = {
                    "color": ARCHITECTURAL_PALETTE["white_slab"],
                    "edge_color": area_edge,
                    "opacity": area_op,
                    "show_edges": True,
                }
            elif visual_style == VisualStyle.REALISTIC:
                show_area_edges = bool(getattr(options, "show_member_edges", True)) and (
                    len(scene.area_ids_rendered) <= 4000
                )
                area_kwargs = {
                    "color": ARCHITECTURAL_PALETTE["slab"],
                    "edge_color": area_edge,
                    "opacity": area_op,
                    "pbr": True,
                    "smooth_shading": False,
                    "metallic": 0.0,
                    "roughness": 0.92,
                    "show_edges": show_area_edges,
                }
            else:
                show_area_edges = bool(getattr(options, "show_member_edges", True)) and (
                    len(scene.area_ids_rendered) <= 4000
                )
                area_kwargs = {
                    "color": ARCHITECTURAL_PALETTE["slab"],
                    "edge_color": area_edge,
                    "opacity": area_op,
                    "show_edges": show_area_edges,
                }
            actors["area"] = plotter.add_mesh(
                scene.area_surface,
                pickable=True,
                name="area_surface",
                **area_kwargs,
            )
            _mark_static_mapper(actors["area"])
        elif scalar_name and _has_scalar(scene.area_surface, scalar_name):
            area_op = min(options.area_opacity, 0.28) if is_single_line else options.area_opacity
            actors["area"] = plotter.add_mesh(
                scene.area_surface,
                scalars=scalar_name,
                clim=clim,
                opacity=area_op,
                show_edges=is_single_line,
                edge_color=("#94a3b8" if light_bg else "#334155") if is_single_line else None,
                show_scalar_bar=False,
                pickable=True,
                name="area_surface",
                **surface_kwargs,
            )
        else:
            area_color = (
                ("#cbd5e1" if light_bg else "#475569")
                if is_single_line
                else "#38bdf8"
            )
            area_edge = (
                ("#94a3b8" if light_bg else "#334155")
                if is_single_line
                else "#0284c7"
            )
            actors["area"] = plotter.add_mesh(
                scene.area_surface,
                color=area_color,
                opacity=min(options.area_opacity, 0.14) if is_single_line else options.area_opacity,
                show_edges=True,
                edge_color=area_edge,
                pickable=True,
                name="area_surface",
            )

    show_edges = (
        bool(getattr(options, "show_member_edges", True))
        and len(scene.member_ids_rendered) < 6000
    )
    nonempty_batches = [
        (mat_key, ds)
        for mat_key, ds in (getattr(scene, "member_solids_by_material", None) or {}).items()
        if _is_nonempty_dataset(ds)
    ]
    if (
        use_arch_style
        and visual_style == VisualStyle.HIDDEN_LINE
        and _is_nonempty_dataset(scene.member_solids)
    ):
        actors["member"] = plotter.add_mesh(
            scene.member_solids,
            color=ARCHITECTURAL_PALETTE["white_clay"],
            show_edges=True,
            edge_color=ARCHITECTURAL_PALETTE["edge_dark"],
            line_width=0.9,
            ambient=0.30,
            diffuse=0.82,
            specular=0.06,
            pickable=True,
            name="member_primary",
        )
        _mark_static_mapper(actors["member"])
    elif (
        use_arch_style
        and visual_style in (VisualStyle.SHADED, VisualStyle.REALISTIC)
        and color_by_val == "role"
        and nonempty_batches
    ):
        style_map = (
            _REALISTIC_MATERIAL_KWARGS
            if visual_style == VisualStyle.REALISTIC
            else _SHADED_MATERIAL_KWARGS
        )
        batch_actors: list[Any] = []
        for mat_key, ds in nonempty_batches:
            mat_kwargs = style_map.get(mat_key, style_map["other"])
            act = plotter.add_mesh(
                ds,
                show_edges=show_edges,
                line_width=1.0,
                pickable=True,
                name=f"member_{mat_key}",
                **mat_kwargs,
            )
            _mark_static_mapper(act)
            actors[f"member_{mat_key}"] = act
            batch_actors.append(act)
        if batch_actors:
            actors["member"] = batch_actors[0]
            actors["member_batches"] = batch_actors
    elif _is_nonempty_dataset(primary_member_ds := (
        scene.member_solids
        if _is_nonempty_dataset(scene.member_solids)
        else (scene.member_lines if _is_nonempty_dataset(scene.member_lines) else None)
    )):
        is_solid = primary_member_ds is scene.member_solids
        lw = 1.0 if is_solid else float(options.line_width)
        if _has_scalar(primary_member_ds, scalar_name):
            extra_kwargs: dict[str, Any] = {}
            if use_arch_style:
                extra_kwargs["show_edges"] = is_solid and show_edges
                extra_kwargs["edge_color"] = ARCHITECTURAL_PALETTE["edge_soft"]
            actors["member"] = plotter.add_mesh(
                primary_member_ds,
                scalars=scalar_name,
                clim=clim,
                line_width=lw,
                show_scalar_bar=False,
                pickable=True,
                name="member_primary",
                **surface_kwargs,
                **extra_kwargs,
            )
        else:
            actors["member"] = plotter.add_mesh(
                primary_member_ds,
                color="#334155" if light_bg else "#94a3b8",
                line_width=lw,
                show_edges=(is_solid and show_edges) if use_arch_style else is_solid,
                edge_color="#64748b" if light_bg else "#334155",
                pickable=True,
                name="member_primary",
            )
        if use_arch_style:
            _mark_static_mapper(actors["member"])

    if _is_nonempty_dataset(scene.diagram_mesh):
        diag_scalar = scalar_name if _has_scalar(scene.diagram_mesh, scalar_name) else ""
        if not diag_scalar:
            for candidate in scene.diagram_mesh.point_data.keys():
                if candidate != "member_index":
                    diag_scalar = candidate
                    break
        if diag_scalar:
            actors["diagram"] = plotter.add_mesh(
                scene.diagram_mesh,
                scalars=diag_scalar,
                clim=clim,
                opacity=0.85,
                show_scalar_bar=False,
                pickable=True,
                name="diagram_mesh",
                **surface_kwargs,
            )
        else:
            actors["diagram"] = plotter.add_mesh(
                scene.diagram_mesh,
                color="#f43f5e",
                opacity=0.85,
                pickable=True,
                name="diagram_mesh",
            )

    if _is_nonempty_dataset(scene.diagram_outline):
        actors["diagram_outline"] = plotter.add_mesh(
            scene.diagram_outline,
            color="#1e293b" if light_bg else "#f8fafc",
            line_width=1.5,
            pickable=False,
            name="diagram_outline",
        )

    if _is_nonempty_dataset(scene.supports_glyphs):
        actors["supports"] = plotter.add_mesh(
            scene.supports_glyphs,
            color="#22c55e",
            pickable=False,
            name="supports_glyphs",
        )

    if _is_nonempty_dataset(scene.loads_glyphs):
        actors["loads"] = plotter.add_mesh(
            scene.loads_glyphs,
            color="#f97316",
            pickable=False,
            name="loads_glyphs",
        )

    if _is_nonempty_dataset(scene.local_axes_glyphs):
        rgb_key = next(
            (
                key
                for key in ("colors", "RGB", "axis_color")
                if key in scene.local_axes_glyphs.point_data
                or key in scene.local_axes_glyphs.cell_data
            ),
            "",
        )
        if rgb_key:
            actors["local_axes"] = plotter.add_mesh(
                scene.local_axes_glyphs,
                scalars=rgb_key,
                rgb=True,
                line_width=2.0,
                show_scalar_bar=False,
                pickable=False,
                name="local_axes_glyphs",
            )
        else:
            actors["local_axes"] = plotter.add_mesh(
                scene.local_axes_glyphs,
                color="#eab308",
                line_width=2.0,
                pickable=False,
                name="local_axes_glyphs",
            )

    if _is_nonempty_dataset(scene.nodes_cloud):
        if _has_scalar(scene.nodes_cloud, scalar_name):
            actors["node"] = plotter.add_mesh(
                scene.nodes_cloud,
                scalars=scalar_name,
                clim=clim,
                render_points_as_spheres=True,
                point_size=8.0,
                show_scalar_bar=False,
                pickable=True,
                name="nodes_cloud",
                **surface_kwargs,
            )
        else:
            actors["node"] = plotter.add_mesh(
                scene.nodes_cloud,
                color="#0f172a" if light_bg else "#e2e8f0",
                render_points_as_spheres=True,
                point_size=8.0,
                pickable=True,
                name="nodes_cloud",
            )

    if not interactive_lod:
        if getattr(options, "show_value_labels", True):
            _add_member_value_labels(plotter, model, scene, options, light_bg=light_bg)

        if (
            getattr(options, "show_loads", False)
            and getattr(scene, "load_label_positions", None) is not None
            and len(getattr(scene, "load_label_texts", ())) > 0
        ):
            _add_load_value_labels(plotter, scene, options, light_bg=light_bg)

    plotter.add_axes()
    if reset_camera:
        apply_camera_preset(plotter, options.camera_preset, compute_model_bounds(model))
    return {k: v for k, v in actors.items() if v is not None}


def _member_label_orientation_deg(
    p1: tuple[float, float, float],
    p2: tuple[float, float, float],
) -> float:
    """Return quantized label angle in (-90, 90] deg (0 for X/vertical, 90 for Y-beams)."""
    dx = float(p2[0]) - float(p1[0])
    dy = float(p2[1]) - float(p1[1])
    dz = float(p2[2]) - float(p1[2])
    horiz = math.hypot(dx, dy)
    if horiz < 1e-6 or abs(dz) > horiz:
        return 0.0
    angle = math.degrees(math.atan2(dy, dx))
    if angle > 90.0:
        angle -= 180.0
    elif angle <= -90.0:
        angle += 180.0
    snapped = round(angle / 15.0) * 15.0
    if snapped <= -90.0:
        snapped = 90.0
    return float(snapped)


def _add_member_value_labels(
    plotter: Any,
    model: UsmModel,
    scene: SceneBuildResult,
    options: DisplayOptions,
    *,
    light_bg: bool,
    max_labels: int = 160,
) -> None:
    """Annotate member midpoints with D/C utilization ratios or peak internal forces."""
    color_by = getattr(options, "color_by", None)
    color_by_val = getattr(color_by, "value", str(color_by or "role"))
    is_dc = options.mode == ViewerMode.UTILIZATION or (
        options.mode == ViewerMode.MODEL and color_by_val == "dc_band"
    )
    is_force = options.mode == ViewerMode.FORCE_DIAGRAM
    if not (is_dc or is_force):
        return
    rendered_ids = set(scene.member_ids_rendered)
    if not rendered_ids:
        return

    node_map = {n.id: n for n in model.nodes}
    case_used = scene.case_used or options.case_name
    candidates: list[tuple[float, tuple[float, float, float], str, float]] = []

    if is_dc:
        from structai.viewer.diagrams import (
            compute_member_utilization,
            compute_rc_member_rebar_cm2,
            is_steel_member,
        )

        section_map = {s.id: s for s in model.sections}
        material_map = {m.id: m for m in model.materials}
        for mem in model.members:
            if mem.id not in rendered_ids or mem.i_node not in node_map or mem.j_node not in node_map:
                continue
            p1, p2 = node_map[mem.i_node].xyz, node_map[mem.j_node].xyz
            mid = (0.5 * (p1[0] + p2[0]), 0.5 * (p1[1] + p2[1]), 0.5 * (p1[2] + p2[2]))
            orient = _member_label_orientation_deg(p1, p2)
            rc_info = compute_rc_member_rebar_cm2(
                model, mem, case_used, section_map=section_map, material_map=material_map
            )
            if rc_info is not None:
                rank = float(rc_info.get("uc", rc_info.get("as_top_cm2", 0.0)))
                candidates.append((rank, mid, str(rc_info["label"]), orient))
            elif is_steel_member(mem, section_map, material_map):
                dc = compute_member_utilization(
                    model, mem, case_used, section_map=section_map, material_map=material_map
                )
                candidates.append((abs(dc), mid, f"{dc:.2f}", orient))
    else:
        from structai.viewer.diagrams import resolve_case_member_forces

        forces_map = resolve_case_member_forces(model, case_used) if case_used else {}
        comp = options.force_component.value
        for mem in model.members:
            if mem.id not in rendered_ids or mem.i_node not in node_map or mem.j_node not in node_map:
                continue
            mf = forces_map.get(mem.id)
            if mf is None:
                continue
            vals = getattr(mf, comp, None)
            if not vals:
                continue
            peak = max(vals, key=lambda v: abs(float(v)))
            p1, p2 = node_map[mem.i_node].xyz, node_map[mem.j_node].xyz
            mid = (0.5 * (p1[0] + p2[0]), 0.5 * (p1[1] + p2[1]), 0.5 * (p1[2] + p2[2]))
            orient = _member_label_orientation_deg(p1, p2)
            candidates.append((abs(float(peak)), mid, f"{float(peak):.1f}", orient))

    if not candidates:
        return
    show_all = bool(getattr(options, "show_all_labels", True))
    if not show_all and len(candidates) > max_labels:
        candidates.sort(key=lambda item: item[0], reverse=True)
        candidates = candidates[:max_labels]

    text_color = "#0f172a" if light_bg else "#fef08a"
    grouped: dict[float, list[tuple[tuple[float, float, float], str]]] = {}
    for _, mid, lbl, orient in candidates:
        grouped.setdefault(orient, []).append((mid, lbl))

    for orient, items in grouped.items():
        pts = np.asarray([it[0] for it in items], dtype=np.float64)
        labels = [it[1] for it in items]
        suffix = "" if abs(orient) < 1e-3 else f"_{int(orient)}"
        _render_point_text_labels(
            plotter,
            pts,
            labels,
            options,
            text_color=text_color,
            actor_name=f"value_labels-labels{suffix}",
            point_labels_name=f"value_labels{suffix}",
            orientation_deg=orient,
        )


def _add_load_value_labels(
    plotter: Any,
    scene: SceneBuildResult,
    options: DisplayOptions,
    *,
    light_bg: bool,
) -> None:
    """Render 3D load magnitude labels at area, line, and point load positions."""
    pos = getattr(scene, "load_label_positions", None)
    texts = list(getattr(scene, "load_label_texts", ()) or ())
    if pos is None or not texts:
        return
    pts = np.asarray(pos, dtype=np.float64)
    text_color = "#b45309" if light_bg else "#f59e0b"
    _render_point_text_labels(
        plotter,
        pts,
        texts,
        options,
        text_color=text_color,
        actor_name="load_labels",
        point_labels_name="load_labels",
    )


def _hex_to_rgb01(hex_color: str) -> tuple[float, float, float]:
    raw = hex_color.lstrip("#")
    return (
        int(raw[0:2], 16) / 255.0,
        int(raw[2:4], 16) / 255.0,
        int(raw[4:6], 16) / 255.0,
    )


def _render_point_text_labels(
    plotter: Any,
    pts: np.ndarray,
    labels: list[str],
    options: DisplayOptions,
    *,
    text_color: str,
    actor_name: str,
    point_labels_name: str,
    orientation_deg: float = 0.0,
) -> None:
    if len(pts) == 0 or len(labels) == 0:
        return
    font_size = max(6, min(32, int(getattr(options, "label_font_size", 10))))
    font_family = str(getattr(options, "label_font_family", "arial") or "arial").lower()
    if font_family not in ("arial", "courier", "times"):
        font_family = "arial"
    try:
        # Use vtkLabeledDataMapper directly instead of vtkLabelPlacementMapper (add_point_labels):
        # vtkLabelPlacementMapper uses an octree that culls/hides labels when zooming in closely,
        # whereas vtkLabeledDataMapper projects every visible 3D position cleanly at all zoom levels.
        import vtk

        vtk_pts = vtk.vtkPoints()
        str_arr = vtk.vtkStringArray()
        str_arr.SetName("Labels")
        for pt, lbl in zip(pts, labels):
            vtk_pts.InsertNextPoint(float(pt[0]), float(pt[1]), float(pt[2]))
            str_arr.InsertNextValue(str(lbl))

        poly = vtk.vtkPolyData()
        poly.SetPoints(vtk_pts)
        poly.GetPointData().AddArray(str_arr)

        mapper = vtk.vtkLabeledDataMapper()
        mapper.SetInputData(poly)
        mapper.SetLabelModeToLabelFieldData()
        mapper.SetFieldDataName("Labels")

        prop = mapper.GetLabelTextProperty()
        prop.SetFontSize(font_size)
        if font_family == "courier":
            prop.SetFontFamilyToCourier()
        elif font_family == "times":
            prop.SetFontFamilyToTimes()
        else:
            prop.SetFontFamilyToArial()
        prop.SetBold(True)
        prop.SetItalic(False)
        prop.SetShadow(True)
        prop.SetJustificationToCentered()
        prop.SetVerticalJustificationToCentered()
        if abs(orientation_deg) > 1e-3:
            prop.SetOrientation(float(orientation_deg))
        prop.SetColor(*_hex_to_rgb01(text_color))

        actor = vtk.vtkActor2D()
        actor.SetMapper(mapper)
        if hasattr(plotter, "add_actor"):
            plotter.add_actor(actor, name=actor_name, pickable=False, reset_camera=False)
            renderer = getattr(plotter, "renderer", None)
            if (
                renderer is not None
                and hasattr(renderer, "actors")
                and actor_name not in renderer.actors
            ):
                renderer.actors[actor_name] = actor
        else:
            plotter.add_point_labels(
                pts,
                labels,
                font_size=font_size,
                font_family=font_family,
                text_color=text_color,
                show_points=False,
                always_visible=True,
                name=point_labels_name,
            )
    except Exception:
        pass


__all__ = [
    "apply_camera_preset",
    "find_cjk_font_path",
    "overlay_chinese_banner",
    "populate_plotter",
    "render_deformed_animation",
    "render_multiview_grid",
    "render_snapshot",
]
