"""Unit and 100k-segment performance tests for Phase 1 (M1) Underlay Engine & Spatial Snap Index."""

from __future__ import annotations

import math
import time
from pathlib import Path

import ezdxf
import fitz
import numpy as np
import pytest

from structai.usm import assert_valid_usm, load_usm
from structai.viewer.layout2d import (
    AffineTransform2D,
    SnapMode,
    SpatialSnapIndex,
    UnderlayDocument,
    load_underlay,
)

_REPO_ROOT = Path(__file__).resolve().parents[3]


def _write_sample_dxf(path: Path) -> Path:
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4  # millimeters
    doc.layers.add("WALL", color=1)
    doc.layers.add("COL", color=3)
    doc.layers.add("AXIS", color=2)

    # Block definition for INSERT expansion test (column outline 600x600 mm)
    blk = doc.blocks.new(name="COL_600")
    blk.add_lwpolyline([(-300, -300), (300, -300), (300, 300), (-300, 300)], close=True)

    msp = doc.modelspace()
    msp.add_line((0, 0), (6000, 0), dxfattribs={"layer": "AXIS"})
    msp.add_line((0, 0), (0, 5000), dxfattribs={"layer": "AXIS"})
    msp.add_lwpolyline([(0, 0), (6000, 0), (6000, 5000)], close=False, dxfattribs={"layer": "WALL"})
    msp.add_arc(center=(3000, 0), radius=1000, start_angle=0, end_angle=180, dxfattribs={"layer": "WALL"})
    msp.add_circle(center=(3000, 2500), radius=500, dxfattribs={"layer": "WALL"})
    msp.add_blockref("COL_600", (6000, 5000), dxfattribs={"layer": "COL"})
    msp.add_text("KL1 300x600", dxfattribs={"layer": "AXIS", "insert": (2500, 200), "height": 300})
    msp.add_mtext("CORE WALL", dxfattribs={"layer": "WALL", "insert": (1000, 1000), "char_height": 250})

    doc.saveas(str(path))
    return path


def _write_sample_pdf(path: Path) -> Path:
    doc = fitz.open()
    page = doc.new_page(width=800, height=600)
    shape = page.new_shape()
    shape.draw_line(fitz.Point(72, 500), fitz.Point(216, 500))  # 144 pt horizontal
    shape.draw_rect(fitz.Rect(72, 428, 144, 500))  # 4 segments
    shape.draw_bezier(fitz.Point(72, 500), fitz.Point(100, 450), fitz.Point(180, 450), fitz.Point(216, 500))
    shape.finish(color=(0.2, 0.4, 0.8), width=1.0, closePath=False)
    shape.commit()
    page.insert_text(fitz.Point(80, 480), "GRID A", fontsize=10)
    doc.save(str(path))
    doc.close()
    return path


def test_dxf_underlay_reader_extracts_entities_inserts_units_and_layers(tmp_path: Path) -> None:
    dxf_path = _write_sample_dxf(tmp_path / "arch_plan.dxf")
    underlay = load_underlay(dxf_path)

    assert underlay.source_format == "dxf"
    assert underlay.unit_scale_to_m == pytest.approx(0.001)
    assert {"AXIS", "WALL", "COL"}.issubset(underlay.layers.keys())
    # Expanded INSERT COL_600 should produce 4 segments in COL layer
    assert underlay.layers["COL"].segment_count == 4
    assert underlay.layers["AXIS"].segment_count == 2
    assert len(underlay.texts) == 2
    assert {t.text for t in underlay.texts} == {"KL1 300x600", "CORE WALL"}

    # Bounds should be in meters (6.0 m x 5.0 m + column overhang 0.3 m)
    b = underlay.bounds()
    assert b is not None
    assert b[1] == pytest.approx(6.3, abs=1e-3)
    assert b[3] == pytest.approx(5.3, abs=1e-3)

    # Layer visibility, dimming & opacity controls
    total = underlay.segment_count
    underlay.set_layer_visible("WALL", False)
    vis_arr = underlay.visible_segments_array()
    assert len(vis_arr) == total - underlay.layers["WALL"].segment_count
    underlay.set_layer_visible("WALL", True)
    underlay.set_all_dimmed(True)
    underlay.set_global_opacity(0.35)
    assert underlay.layers["AXIS"].dimmed is True
    assert underlay.layers["AXIS"].opacity == pytest.approx(0.35)
    assert underlay.layers["AXIS"].effective_color != underlay.layers["AXIS"].color


def test_pdf_underlay_reader_extracts_vector_paths_and_texts(tmp_path: Path) -> None:
    pdf_path = _write_sample_pdf(tmp_path / "arch_plan.pdf")
    underlay = load_underlay(pdf_path, drawing_scale=100.0)

    assert underlay.source_format == "pdf"
    # 1 line + 4 rect edges + 8 bezier segments = 13 segments
    assert underlay.segment_count == 13
    assert any(t.text == "GRID A" for t in underlay.visible_texts())

    # 144 pt @ 1:100 = 2.0 inches * 100 * 0.0254 m/in = 5.08 m
    b = underlay.bounds()
    assert b is not None
    assert (b[1] - b[0]) == pytest.approx(144.0 * (0.0254 / 72.0) * 100.0, rel=1e-4)


def test_two_point_calibration_and_zero_usm_pollution() -> None:
    # Build synthetic underlay segment from (1, 1) to (5, 1) (length 4, angle 0 deg)
    doc = UnderlayDocument.from_segments(
        source_path="mem.dxf",
        source_format="dxf",
        unit_scale_to_m=1.0,
        segments=[
            # Two orthogonal axes + diagonal brace in source space
        ],
    )
    arr = np.array([[1.0, 1.0, 5.0, 1.0], [1.0, 1.0, 1.0, 4.0]], dtype=np.float64)
    doc = UnderlayDocument.from_segments(
        source_path="mem.dxf",
        source_format="dxf",
        unit_scale_to_m=1.0,
        segments=arr,
        segment_layer_names=["AXIS", "AXIS"],
    )

    # Calibrate so (1,1)->(0,0) and (5,1)->(0,8) => scale=2.0, rotation=+90 deg
    tx = doc.apply_two_point_calibration((1.0, 1.0), (5.0, 1.0), (0.0, 0.0), (0.0, 8.0))
    assert isinstance(tx, AffineTransform2D)
    assert tx.scale == pytest.approx(2.0)
    assert tx.rotation_deg == pytest.approx(90.0)

    vis = doc.visible_segments_array()
    assert vis[0, 0] == pytest.approx(0.0, abs=1e-9)
    assert vis[0, 1] == pytest.approx(0.0, abs=1e-9)
    assert vis[0, 2] == pytest.approx(0.0, abs=1e-9)
    assert vis[0, 3] == pytest.approx(8.0, abs=1e-9)

    # Load USM model, index both underlay + USM, verify USM remains untouched & valid
    model = load_usm(_REPO_ROOT / "examples" / "frame_3story_usm.json")
    n_nodes_before = len(model.nodes)
    n_members_before = len(model.members)
    snap_idx = SpatialSnapIndex.from_usm_and_underlay(
        model,
        doc,
        z_range=(3.5, 4.5),
        grid_xs=[0.0, 6.0],
        grid_ys=[0.0, 5.0],
    )
    assert_valid_usm(model)
    assert len(model.nodes) == n_nodes_before
    assert len(model.members) == n_members_before
    assert snap_idx.segment_count > doc.segment_count


def test_spatial_snap_index_supports_all_six_snap_modes() -> None:
    # Diagonal X cross from (0,0)-(4,4) and (0,4)-(4,0), plus horizontal beam (10,2)-(16,2)
    segs = np.array(
        [
            [0.0, 0.0, 4.0, 4.0],
            [0.0, 4.0, 4.0, 0.0],
            [10.0, 2.0, 16.0, 2.0],
        ],
        dtype=np.float64,
    )
    idx = SpatialSnapIndex(cell_size_m=2.0)
    idx.rebuild(
        usm_segments=[(tuple(row[:2]), tuple(row[2:]), f"M{i}") for i, row in enumerate(segs)],  # type: ignore[arg-type]
        grid_xs=[0.0, 8.0],
        grid_ys=[0.0, 6.0],
    )

    # 1. Endpoint
    hit_end = idx.query((0.08, -0.05), radius_m=0.3, modes=SnapMode.ENDPOINT)
    assert hit_end is not None
    assert hit_end.mode == SnapMode.ENDPOINT
    assert hit_end.point == pytest.approx((0.0, 0.0))

    # 2. Grid intersection
    hit_grid = idx.query((8.05, 5.96), radius_m=0.3, modes=SnapMode.GRID_INTERSECTION)
    assert hit_grid is not None
    assert hit_grid.mode == SnapMode.GRID_INTERSECTION
    assert hit_grid.point == pytest.approx((8.0, 6.0))

    # 3. Intersection at (2, 2)
    hit_int = idx.query((2.05, 1.98), radius_m=0.4, modes=SnapMode.INTERSECTION)
    assert hit_int is not None
    assert hit_int.mode == SnapMode.INTERSECTION
    assert hit_int.point == pytest.approx((2.0, 2.0), abs=1e-6)

    # 4. Midpoint at (13, 2)
    hit_mid = idx.query((13.06, 2.05), radius_m=0.4, modes=SnapMode.MIDPOINT)
    assert hit_mid is not None
    assert hit_mid.mode == SnapMode.MIDPOINT
    assert hit_mid.point == pytest.approx((13.0, 2.0))

    # 5. Perpendicular from base point (12, 5) onto beam (10,2)-(16,2) => (12, 2)
    hit_perp = idx.query((12.05, 2.05), radius_m=0.4, modes=SnapMode.PERPENDICULAR, base_point_xy=(12.0, 5.0))
    assert hit_perp is not None
    assert hit_perp.mode == SnapMode.PERPENDICULAR
    assert hit_perp.point == pytest.approx((12.0, 2.0))

    # 6. Nearest along segment (11.2, 2.0)
    hit_near = idx.query((11.2, 2.15), radius_m=0.4, modes=SnapMode.NEAREST)
    assert hit_near is not None
    assert hit_near.mode == SnapMode.NEAREST
    assert hit_near.point == pytest.approx((11.2, 2.0))


def test_underlay_and_snap_performance_100k_segments() -> None:
    n = 100_000
    rng = np.random.default_rng(42)
    base_xy = rng.uniform(0.0, 200.0, size=(n, 2))
    angles = rng.uniform(0.0, 2.0 * math.pi, size=n)
    lengths = rng.uniform(0.5, 3.0, size=n)
    segs = np.column_stack(
        [
            base_xy[:, 0],
            base_xy[:, 1],
            base_xy[:, 0] + np.cos(angles) * lengths,
            base_xy[:, 1] + np.sin(angles) * lengths,
        ]
    )

    t0 = time.perf_counter()
    doc = UnderlayDocument.from_segments(
        source_path="bench_100k.dxf",
        source_format="dxf",
        unit_scale_to_m=1.0,
        segments=segs,
    )
    doc.apply_base_alignment((0.0, 0.0), (10.0, 5.0), rotation_deg=15.0, scale=1.0)
    idx = SpatialSnapIndex(cell_size_m=2.0)
    idx.rebuild(underlay=doc)
    build_elapsed = time.perf_counter() - t0

    assert idx.segment_count == n
    assert build_elapsed < 2.5

    # Warm 1 query then measure median snap query latency (< 10 ms target)
    _ = idx.query((100.0, 100.0), radius_m=1.5)
    t_q0 = time.perf_counter()
    for k in range(25):
        idx.query((50.0 + k * 2.1, 75.0 + k * 1.3), radius_m=1.0)
    avg_query_ms = ((time.perf_counter() - t_q0) / 25.0) * 1000.0
    assert avg_query_ms < 10.0
