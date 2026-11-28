"""VTK/PyVista visualization for Abaqus 2025 joint submodels and global-local comparison."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
import pyvista as pv
from PIL import Image, ImageDraw, ImageFont

from structai.abaqus.handoff import JointHandoffSpec
from structai.usm import UsmModel
from structai.viewer.legend import build_continuous_spec, draw_legend_pil
from structai.viewer.render import (
    apply_camera_preset,
    overlay_chinese_banner,
    populate_plotter,
)
from structai.viewer.scene import build_scene
from structai.viewer.state import (
    CameraPreset,
    DisplayOptions,
    SceneBuildResult,
    ViewerMode,
    is_light_background,
    model_characteristic_span,
    resolve_background_color,
)

from matplotlib.colors import ListedColormap

# Authentic Abaqus CAE 12-band discrete Rainbow spectrum (blue -> cyan -> green -> yellow -> orange -> red).
ABAQUS_RAINBOW_HEX: tuple[str, ...] = (
    "#0000ff",
    "#005cff",
    "#00b8ff",
    "#00ffe0",
    "#00ff80",
    "#00ff00",
    "#80ff00",
    "#ffff00",
    "#ffb800",
    "#ff6e00",
    "#ff2400",
    "#ff0000",
)
ABAQUS_RAINBOW_CMAP = ListedColormap(ABAQUS_RAINBOW_HEX, name="abaqus_rainbow")

_SUBMODEL_SCALAR_MAP: dict[str, tuple[Any, str]] = {
    "Mises_MPa": (ABAQUS_RAINBOW_CMAP, "S, Mises Env (MPa)"),
    "Mises_SNEG_MPa": (ABAQUS_RAINBOW_CMAP, "S, Mises SNEG (MPa)"),
    "Mises_SPOS_MPa": (ABAQUS_RAINBOW_CMAP, "S, Mises SPOS (MPa)"),
    "PEEQ": (ABAQUS_RAINBOW_CMAP, "PEEQ"),
    "U_mag_mm": (ABAQUS_RAINBOW_CMAP, "U, Magnitude (mm)"),
}

# English/international legend titles for the Abaqus scalars, keyed by scalar name.
_SUBMODEL_LEGEND_LABELS: dict[str, tuple[str, str]] = {
    "Mises_MPa": ("S, Mises (Env)", "MPa"),
    "Mises_SNEG_MPa": ("S, Mises (SNEG)", "MPa"),
    "Mises_SPOS_MPa": ("S, Mises (SPOS)", "MPa"),
    "PEEQ": ("PEEQ", ""),
    "U_mag_mm": ("U, Mag", "mm"),
}

_AXIS_NORMALS: dict[str, tuple[float, float, float]] = {
    "x": (1.0, 0.0, 0.0),
    "y": (0.0, 1.0, 0.0),
    "z": (0.0, 0.0, 1.0),
}


def clip_submodel_mesh(
    mesh: pv.DataSet,
    *,
    axis: str | None = None,
    fraction: float = 0.5,
    invert: bool = False,
    normal: tuple[float, float, float] | None = None,
    origin: tuple[float, float, float] | None = None,
) -> tuple[pv.DataSet, tuple[float, float, float] | None]:
    """Slice ``mesh`` with an Abaqus-style View Cut plane and return ``(clipped_mesh, cut_origin)``.

    When neither ``axis`` nor ``normal`` is provided, returns ``(mesh, None)`` unchanged.
    """
    if axis is None and normal is None:
        return mesh, None
    if getattr(mesh, "n_points", 0) == 0:
        return mesh, None

    xmin, xmax, ymin, ymax, zmin, zmax = (float(v) for v in mesh.bounds)
    cx, cy, cz = 0.5 * (xmin + xmax), 0.5 * (ymin + ymax), 0.5 * (zmin + zmax)

    frac = max(0.01, min(0.99, float(fraction)))
    if normal is not None:
        cut_normal = tuple(float(v) for v in normal)
        cut_origin = tuple(float(v) for v in origin) if origin is not None else (cx, cy, cz)
    else:
        ax_key = str(axis or "x").strip().lower()
        if ax_key not in _AXIS_NORMALS:
            raise ValueError(f"Unsupported clip axis '{axis}'. Expected 'x', 'y', or 'z'.")
        cut_normal = _AXIS_NORMALS[ax_key]
        if origin is not None:
            cut_origin = tuple(float(v) for v in origin)
        elif ax_key == "x":
            x_cut = xmin + frac * (xmax - xmin)
            if abs(frac - 0.5) < 1e-6:
                x_cut += 0.5 if invert else -0.5  # keep coplanar X=0 beam web intact on the retained side
            cut_origin = (x_cut, cy, cz)
        elif ax_key == "y":
            y_cut = ymin + frac * (ymax - ymin)
            if abs(frac - 0.5) < 1e-6:
                y_cut += 0.5 if invert else -0.5
            cut_origin = (cx, y_cut, cz)
        else:
            cut_origin = (cx, cy, zmin + frac * (zmax - zmin))

    clipped = mesh.clip(normal=cut_normal, origin=cut_origin, invert=bool(invert))
    if getattr(clipped, "n_points", 0) == 0:
        return mesh, cut_origin
    return clipped, cut_origin


def load_vtu_mesh(vtu_path: str | Path) -> pv.UnstructuredGrid | pv.DataSet:
    """Load an Abaqus submodel ``.vtu`` file into a PyVista dataset."""
    path = Path(vtu_path)
    if not path.is_file():
        raise FileNotFoundError(f"VTU mesh file not found: {path}")
    return pv.read(str(path))


def _warp_submodel(
    mesh: pv.DataSet,
    deform_scale: float | None = None,
) -> pv.DataSet:
    """Return a displacement-warped copy of ``mesh`` when ``U_mm`` is present."""
    if getattr(mesh, "n_points", 0) == 0 or "U_mm" not in mesh.point_data:
        return mesh

    disp = np.asarray(mesh.point_data["U_mm"], dtype=np.float64)
    if disp.ndim != 2 or disp.shape[1] != 3 or disp.shape[0] == 0:
        return mesh

    norms = np.linalg.norm(disp, axis=1)
    max_disp = float(np.max(norms))
    if not math.isfinite(max_disp) or max_disp <= 1e-9:
        return mesh

    if deform_scale is None:
        span = model_characteristic_span(mesh.bounds)
        scale = 0.06 * span / max_disp
    else:
        scale = float(deform_scale)

    if scale == 0.0:
        return mesh
    return mesh.warp_by_vector("U_mm", factor=scale)


def _ascii_title(scalar: str) -> str:
    if scalar in _SUBMODEL_SCALAR_MAP:
        return _SUBMODEL_SCALAR_MAP[scalar][1]
    ascii_only = "".join(ch for ch in (scalar or "") if 32 <= ord(ch) < 127).strip()
    return ascii_only or "Value"


def _submodel_scalar_bar_args(title: str, *, light_bg: bool) -> dict[str, Any]:
    """Legacy VTK scalar-bar arguments, kept for external callers/tests."""
    return {
        "title": title,
        "color": "#0f172a" if light_bg else "#e2e8f0",
        "title_font_size": 14,
        "label_font_size": 12,
        "vertical": True,
        "n_labels": 5,
        "fmt": "%.2f",
    }


def _compute_scalar_clim(mesh: pv.DataSet, scalar: str) -> tuple[float, float] | None:
    if scalar in mesh.point_data:
        arr = np.asarray(mesh.point_data[scalar], dtype=np.float64)
    elif scalar in mesh.cell_data:
        arr = np.asarray(mesh.cell_data[scalar], dtype=np.float64)
    else:
        return None

    if arr.size == 0:
        return None
    lo = float(np.nanmin(arr))
    hi = float(np.nanmax(arr))
    if not (math.isfinite(lo) and math.isfinite(hi)):
        return None
    if hi <= lo:
        return (lo, lo + 1e-6)
    return (lo, hi)


def _populate_submodel_plotter(
    plotter: pv.Plotter,
    mesh: pv.DataSet,
    *,
    scalar: str,
    deform_scale: float | None,
    background_color: str,
    clip_axis: str | None = None,
    clip_fraction: float = 0.5,
    clip_invert: bool = False,
    clip_normal: tuple[float, float, float] | None = None,
    clip_origin: tuple[float, float, float] | None = None,
    n_colors: int = 12,
    edge_width: float = 0.45,
) -> Any:
    """Populate the plotter with Abaqus-style 12-band contours and optional View Cut clipping."""
    bg_hex = resolve_background_color(background_color)
    light_bg = is_light_background(bg_hex)
    plotter.set_background(bg_hex)

    warped = _warp_submodel(mesh, deform_scale=deform_scale)
    display_mesh, _cut_origin = clip_submodel_mesh(
        warped,
        axis=clip_axis,
        fraction=clip_fraction,
        invert=clip_invert,
        normal=clip_normal,
        origin=clip_origin,
    )
    # Compute colour limits from the visible (clipped) mesh so the legend reflects the active cut.
    clim = _compute_scalar_clim(display_mesh, scalar)
    edge_color = "#1e293b" if light_bg else "#0f172a"

    has_scalar = scalar in display_mesh.point_data or scalar in display_mesh.cell_data
    legend_spec: Any = None
    if has_scalar:
        cmap = _SUBMODEL_SCALAR_MAP.get(scalar, (ABAQUS_RAINBOW_CMAP, scalar))[0]
        bar_title = _ascii_title(scalar)
        plotter.add_mesh(
            display_mesh,
            scalars=scalar,
            cmap=cmap,
            n_colors=max(2, int(n_colors)),
            clim=clim,
            show_edges=True,
            edge_color=edge_color,
            line_width=float(edge_width),
            smooth_shading=True,
            specular=0.22,
            specular_power=24.0,
            ambient=0.28,
            diffuse=0.72,
            show_scalar_bar=False,
            name="abaqus_submodel",
        )
        if clim is not None:
            title, unit = _SUBMODEL_LEGEND_LABELS.get(scalar, (bar_title, ""))
            legend_spec = build_continuous_spec(
                title=title,
                unit=unit,
                vmin=float(clim[0]),
                vmax=float(clim[1]),
                cmap=cmap,
            )
    else:
        plotter.add_mesh(
            display_mesh,
            color="#94a3b8" if light_bg else "#64748b",
            show_edges=True,
            edge_color=edge_color,
            line_width=float(edge_width),
            smooth_shading=True,
            name="abaqus_submodel",
        )

    plotter.add_axes()
    apply_camera_preset(plotter, CameraPreset.ISO, warped.bounds)
    return legend_spec


def render_abaqus_joint_snapshot(
    vtu_path: str | Path,
    output_path: str | Path,
    *,
    scalar: str = "Mises_MPa",
    deform_scale: float | None = None,
    background_color: str = "#11161f",
    width: int = 1200,
    height: int = 900,
    title: str = "",
    subtitle: str = "",
    clip_axis: str | None = None,
    clip_fraction: float = 0.5,
    clip_invert: bool = False,
    clip_normal: tuple[float, float, float] | None = None,
    clip_origin: tuple[float, float, float] | None = None,
    n_colors: int = 12,
) -> Path:
    """Render an offscreen Abaqus-style PNG snapshot (with optional View Cut plane) of a ``.vtu`` mesh."""
    bg_hex = resolve_background_color(background_color)
    light_bg = is_light_background(bg_hex)
    mesh = load_vtu_mesh(vtu_path)

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    plotter = pv.Plotter(off_screen=True, window_size=(int(width), int(height)))
    try:
        legend_spec = _populate_submodel_plotter(
            plotter,
            mesh,
            scalar=scalar,
            deform_scale=deform_scale,
            background_color=bg_hex,
            clip_axis=clip_axis,
            clip_fraction=clip_fraction,
            clip_invert=clip_invert,
            clip_normal=clip_normal,
            clip_origin=clip_origin,
            n_colors=n_colors,
        )
        img = plotter.screenshot(return_img=True)
    finally:
        plotter.close()

    img = draw_legend_pil(
        img,
        legend_spec,
        theme="light" if light_bg else "dark",
        position="top-right",
        top_inset=88 if (title or subtitle) else 18,
        bottom_inset=18,
    )

    if title or subtitle:
        img = overlay_chinese_banner(
            img,
            title=title,
            subtitle=subtitle,
            light_theme=light_bg,
        )

    Image.fromarray(img).save(out)
    return out


def render_abaqus_section_cuts(
    vtu_path: str | Path,
    output_dir: str | Path,
    *,
    scalar: str = "Mises_MPa",
    deform_scale: float | None = 0.0,
    background_color: str = "white",
    fraction: float = 0.5,
    title_prefix: str = "",
    panel_size: tuple[int, int] = (900, 680),
    n_colors: int = 12,
) -> dict[str, Path]:
    """Export full view, X/Y/Z mid-plane View Cuts, and a combined 2x2 section-cut summary sheet."""
    vtu = Path(vtu_path)
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = vtu.stem
    bg_hex = resolve_background_color(background_color)
    light_bg = is_light_background(bg_hex)
    mesh = load_vtu_mesh(vtu)
    pw, ph = int(panel_size[0]), int(panel_size[1])

    specs: list[tuple[str, str | None, str]] = [
        ("full", None, "完整模型 / Full Model"),
        ("cut_x", "x", f"X 剖切面 / X-Cut ({fraction * 100:.0f}%)"),
        ("cut_y", "y", f"Y 剖切面 / Y-Cut ({fraction * 100:.0f}%)"),
        ("cut_z", "z", f"Z 水平剖切 / Z-Cut ({fraction * 100:.0f}%)"),
    ]

    paths: dict[str, Path] = {}
    tiles: list[np.ndarray] = []
    for idx, (key, axis, footer_label) in enumerate(specs):
        plotter = pv.Plotter(off_screen=True, window_size=(pw, ph))
        try:
            legend_spec = _populate_submodel_plotter(
                plotter,
                mesh,
                scalar=scalar,
                deform_scale=deform_scale,
                background_color=bg_hex,
                clip_axis=axis,
                clip_fraction=fraction,
                n_colors=n_colors,
            )
            tile = plotter.screenshot(return_img=True)
        finally:
            plotter.close()

        tile = draw_legend_pil(
            tile,
            legend_spec,
            theme="light" if light_bg else "dark",
            position="top-right",
            top_inset=88 if (title_prefix and idx < 2) else 18,
            bottom_inset=48,
        )
        tile_with_footer = overlay_chinese_banner(
            tile,
            footer=footer_label,
            light_theme=light_bg,
        )
        tiles.append(tile_with_footer)

        single_path = out_dir / f"{stem}_{scalar}_{key}.png"
        single_img = tile_with_footer
        if title_prefix:
            single_img = overlay_chinese_banner(
                single_img,
                title=f"{title_prefix} — {footer_label}",
                light_theme=light_bg,
            )
        Image.fromarray(single_img).save(single_path)
        paths[key] = single_path

    top_row = np.concatenate([tiles[0], tiles[1]], axis=1)
    bot_row = np.concatenate([tiles[2], tiles[3]], axis=1)
    grid_img = np.concatenate([top_row, bot_row], axis=0)
    if title_prefix:
        grid_img = overlay_chinese_banner(
            grid_img,
            title=f"{title_prefix} — View Cut 四向剖切云图 ({scalar})",
            light_theme=light_bg,
        )
    sheet_path = out_dir / f"{stem}_{scalar}_view_cuts_2x2.png"
    Image.fromarray(grid_img).save(sheet_path)
    paths["sheet_2x2"] = sheet_path
    return paths


def _load_callout_font(size: int = 16) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Load Microsoft YaHei or fallback sans-serif font for joint ID callouts."""
    for candidate in (
        r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\segoeui.ttf",
        r"C:\Windows\Fonts\arial.ttf",
        "msyh.ttc",
        "arial.ttf",
    ):
        try:
            return ImageFont.truetype(candidate, size=size)
        except OSError:
            continue
    return ImageFont.load_default()


def _resolve_joint_display_point(
    model: UsmModel,
    spec: JointHandoffSpec,
    scene: SceneBuildResult,
    options: DisplayOptions,
) -> tuple[float, float, float]:
    """Return the joint's rendered 3D position matching the left global viewport."""
    x, y, z = (float(spec.node_xyz_m[0]), float(spec.node_xyz_m[1]), float(spec.node_xyz_m[2]))
    if options.mode != ViewerMode.DEFORMED or model.results is None:
        return (x, y, z)
    case_key = scene.case_used or options.case_name or spec.case_name
    disp_map = model.results.node_displacements.get(case_key, {})
    disp = disp_map.get(spec.node_id)
    if disp is None:
        return (x, y, z)
    scale = (
        float(options.scale_factor)
        if options.scale_factor is not None and options.scale_factor > 0.0
        else float(scene.auto_scale_used)
    )
    return (
        x + scale * float(disp.u1),
        y + scale * float(disp.u2),
        z + scale * float(disp.u3),
    )


def _project_world_to_pixel(
    plotter: pv.Plotter,
    point_xyz: tuple[float, float, float],
    image_shape: tuple[int, int],
) -> tuple[float, float] | None:
    """Project a 3D world point onto top-left PIL pixel coordinates in the viewport."""
    img_h, img_w = int(image_shape[0]), int(image_shape[1])
    if img_w <= 0 or img_h <= 0:
        return None
    renderer = getattr(plotter, "renderer", None)
    if renderer is None:
        return None

    renderer.SetWorldPoint(float(point_xyz[0]), float(point_xyz[1]), float(point_xyz[2]), 1.0)
    renderer.WorldToDisplay()
    dx, dy, _ = renderer.GetDisplayPoint()
    if not (math.isfinite(dx) and math.isfinite(dy)):
        return None

    ren_w, ren_h = renderer.GetSize()
    scale_x = float(img_w) / float(ren_w) if ren_w and ren_w > 0 else 1.0
    scale_y = float(img_h) / float(ren_h) if ren_h and ren_h > 0 else 1.0
    px = float(dx) * scale_x
    py = float(img_h) - float(dy) * scale_y
    if not (0.0 <= px <= float(img_w) and 0.0 <= py <= float(img_h)):
        return None
    return (px, py)


def _draw_node_callout(
    image: np.ndarray,
    anchor_px: tuple[float, float],
    label: str,
    *,
    light_theme: bool,
) -> np.ndarray:
    """Draw a crisp CAD-style dot + leader line + pill label for a target node ID."""
    pil_img = Image.fromarray(image).convert("RGBA")
    img_w, img_h = pil_img.size
    draw = ImageDraw.Draw(pil_img)
    font = _load_callout_font(16)

    ax = max(6.0, min(float(img_w - 6), float(anchor_px[0])))
    ay = max(6.0, min(float(img_h - 6), float(anchor_px[1])))

    text_bbox = draw.textbbox((0, 0), label, font=font)
    text_w = float(text_bbox[2] - text_bbox[0])
    text_h = float(text_bbox[3] - text_bbox[1])
    pad_x, pad_y = 9.0, 5.0
    pill_w = text_w + 2.0 * pad_x
    pill_h = max(24.0, text_h + 2.0 * pad_y)
    shelf_len = 18.0

    # Push callout outward from the viewport center so it clears dense framing.
    dx_sign = -1.0 if ax < (0.45 * img_w) else 1.0
    dy_sign = -1.0 if ay <= (0.65 * img_h) else 1.0

    min_x, max_x = 36.0, max(36.0, float(img_w) - 36.0)
    min_y, max_y = 42.0, max(42.0, float(img_h) - 68.0)

    def _compute_elbow(sx: float, sy: float) -> tuple[float, float]:
        ex_cand = ax + sx * 52.0
        ey_cand = ay + sy * 46.0
        return ex_cand, ey_cand

    ex, ey = _compute_elbow(dx_sign, dy_sign)
    # Flip direction if needed so the pill fits strictly inside safe margins.
    if dx_sign < 0 and (ex - shelf_len - pill_w) < min_x:
        dx_sign = 1.0
        ex, ey = _compute_elbow(dx_sign, dy_sign)
    elif dx_sign > 0 and (ex + shelf_len + pill_w) > max_x:
        dx_sign = -1.0
        ex, ey = _compute_elbow(dx_sign, dy_sign)

    if dy_sign < 0 and (ey - 0.5 * pill_h) < min_y:
        dy_sign = 1.0
        ex, ey = _compute_elbow(dx_sign, dy_sign)
    elif dy_sign > 0 and (ey + 0.5 * pill_h) > max_y:
        dy_sign = -1.0
        ex, ey = _compute_elbow(dx_sign, dy_sign)

    ey = max(min_y + 0.5 * pill_h, min(max_y - 0.5 * pill_h, ey))
    if dx_sign >= 0:
        ex = max(min_x, min(max_x - shelf_len - pill_w, ex))
        shelf_end_x = ex + shelf_len
        pill_x0, pill_x1 = shelf_end_x, shelf_end_x + pill_w
    else:
        ex = max(min_x + shelf_len + pill_w, min(max_x, ex))
        shelf_end_x = ex - shelf_len
        pill_x0, pill_x1 = shelf_end_x - pill_w, shelf_end_x

    pill_y0 = ey - 0.5 * pill_h
    pill_y1 = ey + 0.5 * pill_h

    if light_theme:
        accent = (220, 38, 38, 255)
        halo = (255, 255, 255, 240)
        pill_fill = (255, 255, 255, 245)
        text_color = (15, 23, 42, 255)
    else:
        accent = (248, 113, 113, 255)
        halo = (17, 22, 31, 240)
        pill_fill = (21, 28, 40, 242)
        text_color = (241, 245, 249, 255)

    draw.line([(ax, ay), (ex, ey), (shelf_end_x, ey)], fill=accent, width=2)
    draw.ellipse([ax - 5.5, ay - 5.5, ax + 5.5, ay + 5.5], fill=halo)
    draw.ellipse([ax - 4.0, ay - 4.0, ax + 4.0, ay + 4.0], fill=accent)

    draw.rounded_rectangle(
        [pill_x0, pill_y0, pill_x1, pill_y1],
        radius=6,
        fill=pill_fill,
        outline=accent,
        width=2,
    )
    text_x = pill_x0 + 0.5 * (pill_w - text_w) - float(text_bbox[0])
    text_y = pill_y0 + 0.5 * (pill_h - text_h) - float(text_bbox[1])
    draw.text((text_x, text_y), label, font=font, fill=text_color)
    return np.asarray(pil_img.convert("RGB"))


def render_global_local_comparison(
    model: UsmModel,
    spec: JointHandoffSpec,
    vtu_path: str | Path,
    output_path: str | Path,
    *,
    options: DisplayOptions | None = None,
    scalar: str = "Mises_MPa",
    deform_scale: float | None = None,
    panel_size: tuple[int, int] = (900, 680),
    title: str = "",
) -> Path:
    """Render a side-by-side global USM model + local Abaqus submodel comparison PNG."""
    if options is None:
        has_disp = bool(model.results and model.results.node_displacements)
        opts = DisplayOptions(
            mode=ViewerMode.DEFORMED if has_disp else ViewerMode.UTILIZATION,
            case_name=spec.case_name,
            single_line_contours=True,
        )
    else:
        opts = options.model_copy(
            update={
                "case_name": options.case_name or spec.case_name,
                "single_line_contours": True,
            }
        )

    bg_hex = resolve_background_color(opts.background_color)
    light_bg = is_light_background(bg_hex)
    panel_w, panel_h = int(panel_size[0]), int(panel_size[1])

    scene = build_scene(model, opts)
    joint_pt = _resolve_joint_display_point(model, spec, scene, opts)

    left_plotter = pv.Plotter(off_screen=True, window_size=(panel_w, panel_h))
    anchor_px: tuple[float, float] | None = None
    try:
        populate_plotter(left_plotter, model, scene, opts)
        left_img = left_plotter.screenshot(return_img=True)
        anchor_px = _project_world_to_pixel(left_plotter, joint_pt, left_img.shape[:2])
    finally:
        left_plotter.close()

    if anchor_px is not None:
        left_img = _draw_node_callout(
            left_img,
            anchor_px,
            spec.node_id,
            light_theme=light_bg,
        )

    left_img = overlay_chinese_banner(
        left_img,
        footer=f"整体模型 - 节点 {spec.node_id} ({spec.case_name})",
        light_theme=light_bg,
    )

    mesh = load_vtu_mesh(vtu_path)
    right_plotter = pv.Plotter(off_screen=True, window_size=(panel_w, panel_h))
    try:
        submodel_legend = _populate_submodel_plotter(
            right_plotter,
            mesh,
            scalar=scalar,
            deform_scale=deform_scale,
            background_color=bg_hex,
        )
        right_img = right_plotter.screenshot(return_img=True)
    finally:
        right_plotter.close()

    right_img = draw_legend_pil(
        right_img,
        submodel_legend,
        theme="light" if light_bg else "dark",
        position="top-right",
        top_inset=88 if title else 18,
        bottom_inset=48,
    )
    right_img = overlay_chinese_banner(
        right_img,
        footer=f"Abaqus 2025 局部节点 ({spec.joint_type.value})",
        light_theme=light_bg,
    )

    composite = np.concatenate([left_img, right_img], axis=1)
    if title:
        composite = overlay_chinese_banner(
            composite,
            title=title,
            light_theme=light_bg,
        )

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(composite).save(out)
    return out


__all__ = [
    "ABAQUS_RAINBOW_CMAP",
    "ABAQUS_RAINBOW_HEX",
    "clip_submodel_mesh",
    "load_vtu_mesh",
    "render_abaqus_joint_snapshot",
    "render_abaqus_section_cuts",
    "render_global_local_comparison",
]
