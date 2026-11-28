"""Offscreen PyVista snapshot, multiview grid, and animation export utilities."""

from __future__ import annotations

import math
from pathlib import Path

import imageio
import numpy as np
import pyvista as pv
from PIL import Image

from structai.usm import UsmModel
from structai.viewer.banner_utils import _background_rgb, overlay_chinese_banner
from structai.viewer.legend import draw_legend_pil, legend_extent, resolve_legend_spec
from structai.viewer.state import (
    CameraPreset,
    DisplayOptions,
    ViewerFilter,
    ViewerMode,
    compute_model_bounds,
    is_light_background,
)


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
    from structai.viewer.render import _get_build_scene, populate_plotter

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
    from structai.viewer.render import _get_build_scene, apply_camera_preset, populate_plotter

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
    from structai.viewer.render import _get_build_scene, populate_plotter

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
    "render_deformed_animation",
    "render_multiview_grid",
    "render_snapshot",
]
