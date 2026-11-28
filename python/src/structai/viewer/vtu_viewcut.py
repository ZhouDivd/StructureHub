"""Interactive Abaqus VTU rendering and View Cut (plane clipping) controller for the VTK workbench."""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyvista as pv

from structai.viewer.legend import build_continuous_spec
from structai.viewer.state import is_light_background, resolve_background_color
from structai.viewer.submodel import (
    ABAQUS_RAINBOW_CMAP,
    _SUBMODEL_LEGEND_LABELS,
    _warp_submodel,
    clip_submodel_mesh,
    load_vtu_mesh,
)


@dataclass
class VtuViewCutState:
    """Interactive Abaqus VTU View Cut settings."""

    enabled: bool = False
    axis: str = "x"  # "x" | "y" | "z"
    fraction: float = 0.5  # 0.01 .. 0.99 along bounding box
    invert: bool = False
    show_deformed: bool = False


class VtuSessionController:
    """Caches the active VTU mesh and renders Abaqus-style contours with live View Cut clipping."""

    def __init__(self) -> None:
        self.active_path: Path | None = None
        self.raw_mesh: pv.DataSet | None = None
        self.last_range: tuple[float, float] | None = None
        self.legend_spec: Any | None = None
        self.cut_state: VtuViewCutState = VtuViewCutState()
        self.clip_box: tuple[float, float, float, float, float, float] | None = None
        self._loaded_mtime_ns: int | None = None
        self._loaded_size: int | None = None

    def clear(self) -> None:
        self.active_path = None
        self.raw_mesh = None
        self.last_range = None
        self.legend_spec = None
        self.clip_box = None
        self._loaded_mtime_ns = None
        self._loaded_size = None

    def load(self, vtu_path: str | Path) -> pv.DataSet:
        path = Path(vtu_path)
        stat = path.stat() if path.is_file() else None
        mtime_ns = stat.st_mtime_ns if stat is not None else None
        size = stat.st_size if stat is not None else None
        if (
            self.active_path != path
            or self.raw_mesh is None
            or mtime_ns != self._loaded_mtime_ns
            or size != self._loaded_size
        ):
            self.raw_mesh = load_vtu_mesh(path)
            self.active_path = path
            self._loaded_mtime_ns = mtime_ns
            self._loaded_size = size
        return self.raw_mesh

    def cut_coordinate_mm(self) -> float | None:
        """Return the current View Cut coordinate in mm along the active axis."""
        if self.raw_mesh is None or getattr(self.raw_mesh, "n_points", 0) == 0:
            return None
        xmin, xmax, ymin, ymax, zmin, zmax = (float(v) for v in self.raw_mesh.bounds)
        frac = max(0.01, min(0.99, float(self.cut_state.fraction)))
        ax = self.cut_state.axis.lower()
        if ax == "x":
            return xmin + frac * (xmax - xmin)
        if ax == "y":
            return ymin + frac * (ymax - ymin)
        return zmin + frac * (zmax - zmin)

    def render_into_plotter(
        self,
        plotter: Any,
        *,
        scalar: str = "Mises_MPa",
        options: Any = None,
        apply_bg_fn: Any = None,
        reset_camera: bool = True,
    ) -> str:
        """Render the cached VTU mesh with Abaqus 12-band Rainbow + optional View Cut into ``plotter``."""
        if self.raw_mesh is None:
            return ""

        deform_scale = None if self.cut_state.show_deformed else 0.0
        warped = _warp_submodel(self.raw_mesh, deform_scale=deform_scale)

        bg_hex = resolve_background_color(getattr(options, "background_color", "white"))
        light_bg = is_light_background(bg_hex)

        if hasattr(plotter, "clear_actors"):
            plotter.clear_actors()
        else:
            plotter.clear()
        if callable(apply_bg_fn):
            apply_bg_fn(bg_hex)
        else:
            plotter.set_background(bg_hex)

        chosen_scalar = scalar
        if chosen_scalar not in warped.cell_data and chosen_scalar not in warped.point_data:
            for cand in ("Mises_MPa", "U_mag_mm", "PEEQ"):
                if cand in warped.cell_data or cand in warped.point_data:
                    chosen_scalar = cand
                    break
            else:
                chosen_scalar = ""

        display_mesh = warped
        if self.clip_box is not None:
            try:
                boxed = display_mesh.clip_box(bounds=self.clip_box, invert=False)
                if getattr(boxed, "n_points", 0) > 0:
                    display_mesh = boxed
            except Exception:  # pragma: no cover - defensive
                pass
        if self.cut_state.enabled:
            display_mesh, _ = clip_submodel_mesh(
                display_mesh,
                axis=self.cut_state.axis,
                fraction=self.cut_state.fraction,
                invert=self.cut_state.invert,
            )

        edge_color = "#1e293b" if light_bg else "#0f172a"
        if chosen_scalar:
            cmap: Any = ABAQUS_RAINBOW_CMAP
            cmap_override = str(getattr(options, "cmap_override", "") or "").strip()
            if cmap_override:
                cmap = cmap_override
            if getattr(options, "cmap_reverse", False) and isinstance(cmap, str):
                cmap = cmap[:-2] if cmap.endswith("_r") else f"{cmap}_r"

            try:
                raw_lo, raw_hi = display_mesh.get_data_range(chosen_scalar)
            except Exception:  # pragma: no cover - defensive
                raw_lo, raw_hi = 0.0, 1.0
            self.last_range = (float(raw_lo), float(raw_hi))
            lo, hi = float(raw_lo), float(raw_hi)
            if getattr(options, "clim_locked", False):
                c_lo = float(getattr(options, "clim_min", 0.0))
                c_hi = float(getattr(options, "clim_max", 1.0))
                if math.isfinite(c_lo) and math.isfinite(c_hi) and c_hi > c_lo:
                    lo, hi = c_lo, c_hi

            opt_n = int(getattr(options, "n_colors", 256))
            # Default to authentic Abaqus 12 discrete bands when user hasn't customised n_colors.
            n_colors = 12 if opt_n == 256 else max(2, min(256, opt_n))

            plotter.add_mesh(
                display_mesh,
                scalars=chosen_scalar,
                cmap=cmap,
                n_colors=n_colors,
                clim=(lo, hi),
                show_edges=True,
                edge_color=edge_color,
                line_width=0.45,
                smooth_shading=True,
                specular=0.22,
                specular_power=24.0,
                ambient=0.28,
                diffuse=0.72,
                show_scalar_bar=False,
                name="vtu_submodel",
            )
            title, unit = _SUBMODEL_LEGEND_LABELS.get(chosen_scalar, (chosen_scalar, ""))
            self.legend_spec = build_continuous_spec(
                title=title,
                unit=unit,
                vmin=lo,
                vmax=hi,
                cmap=cmap,
            )
        else:
            self.last_range = None
            plotter.add_mesh(
                display_mesh,
                show_edges=True,
                edge_color=edge_color,
                line_width=0.45,
                smooth_shading=True,
                name="vtu_submodel",
            )
            self.legend_spec = None

        if reset_camera:
            plotter.reset_camera()
        if hasattr(plotter, "render"):
            plotter.render()
        return chosen_scalar


__all__ = [
    "VtuSessionController",
    "VtuViewCutState",
]
