"""VTK/PyVista visualization for Abaqus 2025 joint submodels and global-local comparison."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
import pyvista as pv
from PIL import Image

from structai.abaqus.handoff import JointHandoffSpec
from structai.usm import UsmModel
from structai.viewer.render import (
    apply_camera_preset,
    overlay_chinese_banner,
    populate_plotter,
)
from structai.viewer.scene import build_scene
from structai.viewer.state import (
    CameraPreset,
    DisplayOptions,
    ViewerMode,
    compute_model_bounds,
    is_light_background,
    model_characteristic_span,
    resolve_background_color,
)

_SUBMODEL_SCALAR_MAP: dict[str, tuple[str, str]] = {
    "Mises_MPa": ("turbo", "Mises (MPa)"),
    "PEEQ": ("plasma", "PEEQ"),
    "U_mag_mm": ("viridis", "Disp (mm)"),
}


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
) -> None:
    bg_hex = resolve_background_color(background_color)
    light_bg = is_light_background(bg_hex)
    plotter.set_background(bg_hex)

    warped = _warp_submodel(mesh, deform_scale=deform_scale)
    edge_color = "#475569" if light_bg else "#1e293b"

    has_scalar = scalar in warped.point_data or scalar in warped.cell_data
    if has_scalar:
        cmap = _SUBMODEL_SCALAR_MAP.get(scalar, ("turbo", scalar))[0]
        bar_title = _ascii_title(scalar)
        clim = _compute_scalar_clim(warped, scalar)
        plotter.add_mesh(
            warped,
            scalars=scalar,
            cmap=cmap,
            clim=clim,
            show_edges=True,
            edge_color=edge_color,
            show_scalar_bar=True,
            scalar_bar_args=_submodel_scalar_bar_args(bar_title, light_bg=light_bg),
            name="abaqus_submodel",
        )
    else:
        plotter.add_mesh(
            warped,
            color="#94a3b8" if light_bg else "#64748b",
            show_edges=True,
            edge_color=edge_color,
            name="abaqus_submodel",
        )

    plotter.add_axes()
    apply_camera_preset(plotter, CameraPreset.ISO, warped.bounds)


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
) -> Path:
    """Render an offscreen PNG snapshot of an Abaqus 2025 submodel ``.vtu`` mesh."""
    bg_hex = resolve_background_color(background_color)
    light_bg = is_light_background(bg_hex)
    mesh = load_vtu_mesh(vtu_path)

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    plotter = pv.Plotter(off_screen=True, window_size=(int(width), int(height)))
    try:
        _populate_submodel_plotter(
            plotter,
            mesh,
            scalar=scalar,
            deform_scale=deform_scale,
            background_color=bg_hex,
        )
        img = plotter.screenshot(return_img=True)
    finally:
        plotter.close()

    if title or subtitle:
        img = overlay_chinese_banner(
            img,
            title=title,
            subtitle=subtitle,
            light_theme=light_bg,
        )

    Image.fromarray(img).save(out)
    return out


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
    bounds = compute_model_bounds(model)
    span = model_characteristic_span(bounds)

    left_plotter = pv.Plotter(off_screen=True, window_size=(panel_w, panel_h))
    try:
        populate_plotter(left_plotter, model, scene, opts)
        marker = pv.Sphere(radius=0.04 * span, center=spec.node_xyz_m)
        left_plotter.add_mesh(
            marker,
            color="#ef4444",
            pickable=False,
            name="joint_highlight",
        )
        left_img = left_plotter.screenshot(return_img=True)
    finally:
        left_plotter.close()

    left_img = overlay_chinese_banner(
        left_img,
        footer=f"整体模型 - 节点 {spec.node_id} ({spec.case_name})",
        light_theme=light_bg,
    )

    mesh = load_vtu_mesh(vtu_path)
    right_plotter = pv.Plotter(off_screen=True, window_size=(panel_w, panel_h))
    try:
        _populate_submodel_plotter(
            right_plotter,
            mesh,
            scalar=scalar,
            deform_scale=deform_scale,
            background_color=bg_hex,
        )
        right_img = right_plotter.screenshot(return_img=True)
    finally:
        right_plotter.close()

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
    "load_vtu_mesh",
    "render_abaqus_joint_snapshot",
    "render_global_local_comparison",
]
