"""VTK/PyVista scene population, camera presets, CJK banner overlay, and offscreen export."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import imageio
import numpy as np
import pyvista as pv
from PIL import Image, ImageDraw, ImageFont

from structai.usm import UsmModel
from structai.viewer.legend import (
    DIVERGING_SCALARS,
    draw_legend_pil,
    legend_extent,
    resolve_legend_spec,
    role_colormap,
    symmetric_range,
    utilization_colormap,
)
from structai.viewer.state import (
    CameraPreset,
    DisplayOptions,
    SceneBuildResult,
    ViewerFilter,
    ViewerMode,
    compute_model_bounds,
    is_light_background,
    model_characteristic_span,
    resolve_background_color,
)

try:
    from structai.viewer.scene import build_scene
except ImportError:  # pragma: no cover - allows unit tests when scene.py is built concurrently
    build_scene = None  # type: ignore[assignment]


_CJK_FONT_CANDIDATES: tuple[str, ...] = (
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\Deng.ttf",
    r"C:\Windows\Fonts\simsun.ttc",
    r"C:\Windows\Fonts\msyhbd.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/STHeiti Light.ttc",
)

def _get_build_scene() -> Any:
    if build_scene is not None:
        return build_scene
    from structai.viewer.scene import build_scene as imported_build_scene

    return imported_build_scene


def find_cjk_font_path() -> Path | None:
    """Locate an installed TrueType/OpenType font with CJK glyph support."""
    for raw_path in _CJK_FONT_CANDIDATES:
        candidate = Path(raw_path)
        if candidate.is_file():
            return candidate
    return None


def _load_font(font_path: Path | None, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    if font_path is not None:
        try:
            return ImageFont.truetype(str(font_path), size=size)
        except OSError:
            pass
    return ImageFont.load_default()


def _background_rgb(background_color: str) -> tuple[int, int, int]:
    """Resolve a background colour string into an RGB triple."""
    hex_value = resolve_background_color(background_color).lstrip("#")
    if len(hex_value) == 3:
        hex_value = "".join(ch * 2 for ch in hex_value)
    try:
        return (int(hex_value[0:2], 16), int(hex_value[2:4], 16), int(hex_value[4:6], 16))
    except ValueError:
        return (255, 255, 255)


def overlay_chinese_banner(
    image: np.ndarray,
    title: str = "",
    subtitle: str = "",
    footer: str = "",
    *,
    light_theme: bool = False,
) -> np.ndarray:
    """Draw semi-transparent header/footer strips with CJK/ASCII text via Pillow."""
    arr = np.asarray(image)
    if arr.ndim != 3 or arr.shape[2] not in (3, 4):
        raise ValueError(f"Expected HxWx3 or HxWx4 image array, got shape {arr.shape}")

    has_alpha = arr.shape[2] == 4
    arr_u8 = arr.astype(np.uint8, copy=False)
    if not (title or subtitle or footer):
        return arr_u8.copy()

    base = Image.fromarray(arr_u8, mode="RGBA" if has_alpha else "RGB").convert("RGBA")
    width, height = base.size
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    font_path = find_cjk_font_path()
    title_size = max(18, min(32, height // 30))
    sub_size = max(13, min(22, height // 44))
    footer_size = max(12, min(18, height // 50))

    title_font = _load_font(font_path, title_size)
    sub_font = _load_font(font_path, sub_size)
    footer_font = _load_font(font_path, footer_size)

    pad_x = max(16, width // 64)
    pad_y = max(10, height // 80)

    if light_theme:
        strip_fill = (248, 250, 252, 232)
        accent_line = (2, 132, 199, 220)
        title_color = (15, 23, 42, 255)
        sub_color = (71, 85, 105, 255)
        footer_border = (148, 163, 184, 210)
        footer_color = (30, 41, 59, 255)
    else:
        strip_fill = (15, 23, 42, 210)
        accent_line = (56, 189, 248, 220)
        title_color = (248, 250, 252, 255)
        sub_color = (203, 213, 225, 255)
        footer_border = (100, 116, 139, 200)
        footer_color = (226, 232, 240, 255)

    if title or subtitle:
        lines: list[tuple[str, Any, tuple[int, int, int, int], int]] = []
        total_h = pad_y * 2
        if title:
            bbox = draw.textbbox((0, 0), title, font=title_font)
            th = max(title_size, bbox[3] - bbox[1])
            lines.append((title, title_font, title_color, th))
            total_h += th
        if subtitle:
            bbox = draw.textbbox((0, 0), subtitle, font=sub_font)
            sh = max(sub_size, bbox[3] - bbox[1])
            if lines:
                total_h += 4
            lines.append((subtitle, sub_font, sub_color, sh))
            total_h += sh

        draw.rectangle([(0, 0), (width, total_h)], fill=strip_fill)
        draw.line([(0, total_h), (width, total_h)], fill=accent_line, width=2)

        y_cursor = pad_y
        for idx, (text, font, color, line_h) in enumerate(lines):
            draw.text((pad_x, y_cursor), text, font=font, fill=color)
            y_cursor += line_h + (4 if idx == 0 and len(lines) > 1 else 0)

    if footer:
        bbox = draw.textbbox((0, 0), footer, font=footer_font)
        fh = max(footer_size, bbox[3] - bbox[1])
        strip_h = fh + pad_y * 2
        y_top = max(0, height - strip_h)
        draw.rectangle([(0, y_top), (width, height)], fill=strip_fill)
        draw.line([(0, y_top), (width, y_top)], fill=footer_border, width=1)
        draw.text((pad_x, y_top + pad_y), footer, font=footer_font, fill=footer_color)

    composited = Image.alpha_composite(base, overlay)
    if not has_alpha:
        composited = composited.convert("RGB")
    return np.asarray(composited, dtype=np.uint8)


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


def populate_plotter(
    plotter: Any,
    model: UsmModel,
    scene: SceneBuildResult,
    options: DisplayOptions,
    *,
    reset_camera: bool = True,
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
        if scalar_name and _has_scalar(scene.area_surface, scalar_name):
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

    primary_member_ds = (
        scene.member_solids
        if _is_nonempty_dataset(scene.member_solids)
        else (scene.member_lines if _is_nonempty_dataset(scene.member_lines) else None)
    )
    if primary_member_ds is not None:
        is_solid = primary_member_ds is scene.member_solids
        lw = 1.0 if is_solid else float(options.line_width)
        if _has_scalar(primary_member_ds, scalar_name):
            actors["member"] = plotter.add_mesh(
                primary_member_ds,
                scalars=scalar_name,
                clim=clim,
                line_width=lw,
                show_scalar_bar=False,
                pickable=True,
                name="member_primary",
                **surface_kwargs,
            )
        else:
            actors["member"] = plotter.add_mesh(
                primary_member_ds,
                color="#334155" if light_bg else "#94a3b8",
                line_width=lw,
                show_edges=is_solid,
                edge_color="#64748b" if light_bg else "#334155",
                pickable=True,
                name="member_primary",
            )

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

    if getattr(options, "show_value_labels", True):
        _add_member_value_labels(plotter, model, scene, options, light_bg=light_bg)

    plotter.add_axes()
    if reset_camera:
        apply_camera_preset(plotter, options.camera_preset, compute_model_bounds(model))
    return {k: v for k, v in actors.items() if v is not None}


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
    color_by_val = getattr(getattr(options, "color_by", None), "value", str(getattr(options, "color_by", "role")))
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
    candidates: list[tuple[float, tuple[float, float, float], str]] = []

    if is_dc:
        from structai.viewer.diagrams import (
            compute_member_utilization,
            compute_rc_member_rebar_cm2,
        )

        section_map = {s.id: s for s in model.sections}
        material_map = {m.id: m for m in model.materials}
        for mem in model.members:
            if mem.id not in rendered_ids or mem.i_node not in node_map or mem.j_node not in node_map:
                continue
            p1, p2 = node_map[mem.i_node].xyz, node_map[mem.j_node].xyz
            mid = (0.5 * (p1[0] + p2[0]), 0.5 * (p1[1] + p2[1]), 0.5 * (p1[2] + p2[2]))
            rc_info = compute_rc_member_rebar_cm2(
                model, mem, case_used, section_map=section_map, material_map=material_map
            )
            if rc_info is not None:
                rank = float(rc_info.get("uc", rc_info.get("as_top_cm2", 0.0)))
                candidates.append((rank, mid, str(rc_info["label"])))
            else:
                dc = compute_member_utilization(
                    model, mem, case_used, section_map=section_map, material_map=material_map
                )
                candidates.append((abs(dc), mid, f"{dc:.2f}"))
    else:
        forces_map = (
            model.results.member_forces.get(case_used, {})
            if (model.results is not None and case_used)
            else {}
        )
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
            candidates.append((abs(float(peak)), mid, f"{float(peak):.1f}"))

    if not candidates:
        return
    show_all = bool(getattr(options, "show_all_labels", True))
    if not show_all and len(candidates) > max_labels:
        candidates.sort(key=lambda item: item[0], reverse=True)
        candidates = candidates[:max_labels]

    font_size = max(6, min(32, int(getattr(options, "label_font_size", 10))))
    font_family = str(getattr(options, "label_font_family", "arial") or "arial").lower()
    if font_family not in ("arial", "courier", "times"):
        font_family = "arial"

    pts = np.asarray([c[1] for c in candidates], dtype=np.float64)
    labels = [c[2] for c in candidates]
    try:
        # Use vtkLabeledDataMapper directly instead of vtkLabelPlacementMapper (add_point_labels):
        # vtkLabelPlacementMapper uses an octree that culls/hides labels when zooming in closely,
        # whereas vtkLabeledDataMapper projects every visible 3D midpoint cleanly at all zoom levels.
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
        if light_bg:
            prop.SetColor(0.06, 0.09, 0.16)  # #0f172a
        else:
            prop.SetColor(0.996, 0.941, 0.541)  # #fef08a

        actor = vtk.vtkActor2D()
        actor.SetMapper(mapper)
        if hasattr(plotter, "add_actor"):
            plotter.add_actor(actor, name="value_labels-labels", pickable=False, reset_camera=False)
            renderer = getattr(plotter, "renderer", None)
            if renderer is not None and hasattr(renderer, "actors") and "value_labels-labels" not in renderer.actors:
                renderer.actors["value_labels-labels"] = actor
        else:
            plotter.add_point_labels(
                pts,
                labels,
                font_size=font_size,
                font_family=font_family,
                show_points=False,
                always_visible=True,
                name="value_labels",
            )
    except Exception:
        pass


def render_snapshot(
    model: UsmModel,
    output_path: str | Path,
    options: DisplayOptions | None = None,
    flt: ViewerFilter | None = None,
    width: int = 1600,
    height: int = 1000,
    title: str = "",
    subtitle: str = "",
) -> Path:
    """Render a single offscreen PNG snapshot with optional CJK banner."""
    opts = options or DisplayOptions()
    light_theme = is_light_background(opts.background_color)
    build_scene_fn = _get_build_scene()
    scene = build_scene_fn(model, opts, flt)

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    plotter = pv.Plotter(off_screen=True, window_size=(width, height))
    try:
        populate_plotter(plotter, model, scene, opts)
        img = plotter.screenshot(return_img=True)
    finally:
        plotter.close()

    img = draw_legend_pil(
        img,
        resolve_legend_spec(scene, opts),
        theme="light" if light_theme else "dark",
        position="right",
        top_inset=76 if (title or subtitle) else 18,
        bottom_inset=18,
    )

    if title or subtitle:
        img = overlay_chinese_banner(
            img,
            title=title,
            subtitle=subtitle,
            light_theme=light_theme,
        )

    Image.fromarray(img).save(out)
    return out


def render_multiview_grid(
    model: UsmModel,
    output_path: str | Path,
    options: DisplayOptions | None = None,
    flt: ViewerFilter | None = None,
    panel_size: tuple[int, int] = (900, 620),
    title: str = "",
    legend_gutter: bool = True,
) -> Path:
    """Render a 2x2 multiview grid (ISO, TOP, FRONT, RIGHT) into a single PNG.

    With ``legend_gutter`` the canvas is widened on the right so the colour
    legend sits in its own strip instead of covering a panel; the four panels
    keep their requested size.
    """
    opts = options or DisplayOptions()
    light_theme = is_light_background(opts.background_color)
    build_scene_fn = _get_build_scene()
    scene = build_scene_fn(model, opts, flt)
    bounds = compute_model_bounds(model)

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    panels_spec: tuple[tuple[CameraPreset, str], ...] = (
        (CameraPreset.ISO, "等轴测 ISO"),
        (CameraPreset.TOP, "平面 TOP"),
        (CameraPreset.FRONT, "正立面 FRONT"),
        (CameraPreset.RIGHT, "侧立面 RIGHT"),
    )

    panel_w, panel_h = int(panel_size[0]), int(panel_size[1])
    rendered_panels: list[np.ndarray] = []

    plotter = pv.Plotter(off_screen=True, window_size=(panel_w, panel_h))
    try:
        populate_plotter(plotter, model, scene, opts)
        for preset, label in panels_spec:
            apply_camera_preset(plotter, preset, bounds)
            img = plotter.screenshot(return_img=True)
            rendered_panels.append(
                overlay_chinese_banner(img, footer=label, light_theme=light_theme)
            )
    finally:
        plotter.close()

    top_row = np.concatenate([rendered_panels[0], rendered_panels[1]], axis=1)
    bottom_row = np.concatenate([rendered_panels[2], rendered_panels[3]], axis=1)
    grid = np.concatenate([top_row, bottom_row], axis=0)

    spec = resolve_legend_spec(scene, opts)
    theme = "light" if light_theme else "dark"
    if spec is not None and (spec.entries or spec.ticks):
        if legend_gutter:
            # Reserve a gutter on the right so the card never covers a panel.
            scale = max(0.8, min(1.5, grid.shape[0] / 900.0))
            card_w, _card_h = legend_extent(spec, image_height=int(grid.shape[0]), theme=theme)
            gutter = card_w + int(round(42 * scale))
            channels = grid.shape[2] if grid.ndim == 3 else 1
            strip = np.empty((grid.shape[0], gutter, channels), dtype=grid.dtype)
            strip[:, :] = np.asarray(_background_rgb(opts.background_color), dtype=grid.dtype).reshape(
                1, 1, channels
            )
            grid = np.concatenate([grid, strip], axis=1)

    grid = draw_legend_pil(
        grid,
        spec,
        theme=theme,
        position="right",
        top_inset=84 if title else 20,
        bottom_inset=20,
        max_height=int(panel_h * 0.92),
    )

    if title:
        grid = overlay_chinese_banner(grid, title=title, light_theme=light_theme)

    Image.fromarray(grid).save(out)
    return out


def render_deformed_animation(
    model: UsmModel,
    output_path: str | Path,
    options: DisplayOptions | None = None,
    flt: ViewerFilter | None = None,
    n_frames: int = 24,
    fps: int = 15,
    width: int = 1280,
    height: int = 720,
    title: str = "",
) -> Path:
    """Render a deformed or modal phase animation to MP4 (or GIF)."""
    base_opts = (options or DisplayOptions(mode=ViewerMode.DEFORMED)).model_copy()
    if base_opts.mode not in (ViewerMode.DEFORMED, ViewerMode.MODAL):
        base_opts = base_opts.model_copy(update={"mode": ViewerMode.DEFORMED})
    light_theme = is_light_background(base_opts.background_color)

    aligned_w = max(16, (int(width) // 16) * 16)
    aligned_h = max(16, (int(height) // 16) * 16)
    total_frames = max(2, int(n_frames))

    build_scene_fn = _get_build_scene()
    ref_scene = build_scene_fn(model, base_opts, flt)
    base_scale = (
        float(base_opts.scale_factor)
        if base_opts.scale_factor is not None
        else float(ref_scene.auto_scale_used or 1.0)
    )

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    is_gif = out.suffix.lower() == ".gif"

    writer = (
        imageio.get_writer(str(out), mode="I", fps=fps, loop=0)
        if is_gif
        else imageio.get_writer(str(out), fps=fps, codec="libx264", macro_block_size=1)
    )
    plotter = pv.Plotter(off_screen=True, window_size=(aligned_w, aligned_h))
    try:
        for k in range(total_frames):
            angle = 2.0 * math.pi * k / total_frames
            phase = (
                math.sin(angle)
                if base_opts.mode == ViewerMode.MODAL
                else 0.5 * (1.0 - math.cos(angle))
            )
            frame_opts = base_opts.model_copy(update={"scale_factor": base_scale * phase})
            frame_scene = build_scene_fn(model, frame_opts, flt)
            populate_plotter(plotter, model, frame_scene, frame_opts)
            frame_img = plotter.screenshot(return_img=True)
            frame_img = draw_legend_pil(
                frame_img,
                resolve_legend_spec(frame_scene, frame_opts),
                theme="light" if light_theme else "dark",
                position="right",
                top_inset=76 if title else 18,
                bottom_inset=18,
            )
            if title:
                frame_img = overlay_chinese_banner(
                    frame_img,
                    title=title,
                    subtitle=f"Frame {k + 1}/{total_frames} | Scale x{phase:.2f}",
                    light_theme=light_theme,
                )
            writer.append_data(frame_img)
    finally:
        plotter.close()
        writer.close()

    return out


__all__ = [
    "apply_camera_preset",
    "find_cjk_font_path",
    "overlay_chinese_banner",
    "populate_plotter",
    "render_deformed_animation",
    "render_multiview_grid",
    "render_snapshot",
]
