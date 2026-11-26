"""Tests for Abaqus-style 12-band Rainbow rendering, offline View Cut export, and interactive VTU clipping."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pyvista as pv
import pytest

from structai.viewer.submodel import (
    ABAQUS_RAINBOW_CMAP,
    clip_submodel_mesh,
    render_abaqus_joint_snapshot,
    render_abaqus_section_cuts,
)
from structai.viewer.vtu_viewcut import VtuSessionController


def _make_sample_vtu(tmp_path: Path) -> Path:
    grid = pv.Box(bounds=(-300.0, 300.0, -300.0, 300.0, -500.0, 500.0)).triangulate().subdivide(2)
    ug = grid.cast_to_unstructured_grid()
    pts = np.asarray(ug.points, dtype=np.float64)
    ug.point_data["Mises_MPa"] = np.clip(100.0 + 0.5 * np.abs(pts[:, 2]), 50.0, 450.0)
    ug.point_data["U_mm"] = np.zeros_like(pts)
    ug.point_data["U_mag_mm"] = np.zeros(len(pts), dtype=np.float64)
    vtu_path = tmp_path / "sample_joint.vtu"
    ug.save(vtu_path)
    return vtu_path


def test_clip_submodel_mesh_reduces_bounds_along_axis(tmp_path: Path) -> None:
    vtu = _make_sample_vtu(tmp_path)
    mesh = pv.read(vtu)

    clipped_x, origin_x = clip_submodel_mesh(mesh, axis="x", fraction=0.5, invert=False)
    assert origin_x is not None
    assert origin_x[0] == pytest.approx(-0.5, abs=1e-3)
    assert clipped_x.bounds[0] >= -1.0  # PyVista invert=False keeps +normal side (x >= -0.5)

    clipped_inv, _ = clip_submodel_mesh(mesh, axis="x", fraction=0.5, invert=True)
    assert clipped_inv.bounds[1] <= 1.0  # PyVista invert=True keeps -normal side (x <= 0)


def test_offline_section_cuts_and_snapshot_export(tmp_path: Path) -> None:
    vtu = _make_sample_vtu(tmp_path)
    assert ABAQUS_RAINBOW_CMAP.N == 12

    snap = render_abaqus_joint_snapshot(
        vtu,
        tmp_path / "cut_x.png",
        scalar="Mises_MPa",
        deform_scale=0.0,
        background_color="white",
        clip_axis="x",
        clip_fraction=0.5,
        width=600,
        height=450,
    )
    assert snap.is_file() and snap.stat().st_size > 1000

    out = render_abaqus_section_cuts(
        vtu,
        tmp_path / "cuts",
        scalar="Mises_MPa",
        deform_scale=0.0,
        background_color="white",
        panel_size=(480, 360),
    )
    for key in ("full", "cut_x", "cut_y", "cut_z", "sheet_2x2"):
        assert key in out and out[key].is_file() and out[key].stat().st_size > 1000


def test_vtu_session_controller_live_viewcut(tmp_path: Path) -> None:
    vtu = _make_sample_vtu(tmp_path)
    ctrl = VtuSessionController()
    ctrl.load(vtu)
    assert ctrl.cut_coordinate_mm() == pytest.approx(0.0, abs=1e-3)

    plotter = pv.Plotter(off_screen=True, window_size=(400, 300))
    try:
        ctrl.cut_state.enabled = True
        ctrl.cut_state.axis = "y"
        ctrl.cut_state.fraction = 0.5
        ctrl.clip_box = (-150.0, 150.0, -300.0, 300.0, -250.0, 250.0)
        scalar = ctrl.render_into_plotter(plotter, scalar="Mises_MPa", reset_camera=False)
        assert scalar == "Mises_MPa"
        assert ctrl.last_range is not None
        assert ctrl.legend_spec is not None
        ctrl.clip_box = None
        ctrl.cut_state.enabled = False
        scalar_reset = ctrl.render_into_plotter(plotter, scalar="Mises_MPa", reset_camera=False)
        assert scalar_reset == "Mises_MPa"
    finally:
        plotter.close()
