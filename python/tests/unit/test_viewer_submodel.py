"""Unit tests for Abaqus submodel VTU and global-local comparison PyVista rendering."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
import pyvista as pv
from PIL import Image

from structai.abaqus.handoff import extract_joint_handoff
from structai.usm import (
    DisplacementResult,
    Material,
    Member,
    MemberForceResult,
    Meta,
    Node,
    Section,
    UsmModel,
    UsmResults,
    compute_csi_axes,
)
from structai.viewer.state import DisplayOptions, ViewerMode
from structai.viewer.submodel import (
    _draw_node_callout,
    _warp_submodel,
    load_vtu_mesh,
    render_abaqus_joint_snapshot,
    render_global_local_comparison,
)


def _write_synthetic_joint_vtu(vtu_path: Path) -> Path:
    """Create a synthetic hollow-sphere + stub-cylinder UnstructuredGrid VTU file."""
    sphere = pv.Sphere(radius=150.0, theta_resolution=16, phi_resolution=12)
    stub_x = pv.Cylinder(
        center=(240.0, 0.0, 0.0),
        direction=(1.0, 0.0, 0.0),
        radius=44.5,
        height=260.0,
        resolution=16,
    )
    stub_z = pv.Cylinder(
        center=(0.0, 0.0, 240.0),
        direction=(0.0, 0.0, 1.0),
        radius=44.5,
        height=260.0,
        resolution=16,
    )
    combined = sphere.merge(stub_x).merge(stub_z).cast_to_unstructured_grid()

    pts = np.asarray(combined.points, dtype=np.float64)
    u_mm = np.column_stack(
        [
            0.003 * pts[:, 0],
            -0.0015 * pts[:, 1],
            0.002 * pts[:, 2],
        ]
    )
    combined.point_data["U_mm"] = u_mm.astype(np.float32)
    combined.point_data["U_mag_mm"] = np.linalg.norm(u_mm, axis=1).astype(np.float32)

    centers = np.asarray(combined.cell_centers().points, dtype=np.float64)
    dist = np.linalg.norm(centers, axis=1)
    combined.cell_data["Mises_MPa"] = (110.0 + 210.0 * np.exp(-dist / 180.0)).astype(np.float32)
    combined.cell_data["PEEQ"] = np.maximum(0.0, 0.012 * (1.0 - dist / 260.0)).astype(np.float32)

    combined.save(str(vtu_path))
    return vtu_path


def _sample_truss_joint_model() -> UsmModel:
    """Create a small 3D pipe-truss joint model for global-local handoff rendering."""
    case_name = "ULS_1.3D_1.5L"
    return UsmModel(
        meta=Meta(project="SubmodelViewerTest"),
        materials=[
            Material(
                id="Q355",
                type="steel",
                grade="Q355B",
                e=2.06e8,
                nu=0.3,
                density=78.5,
                fy=355000.0,
            ),
        ],
        sections=[
            Section(
                id="PIPE114x6",
                shape="pipe",
                dims={"od": 0.114, "tw": 0.006},
                material_id="Q355",
            ),
        ],
        nodes=[
            Node(id="N0", xyz=(4.0, 4.0, 3.0)),
            Node(id="N1", xyz=(0.0, 4.0, 3.0), restraint=(True, True, True, False, False, False)),
            Node(id="N2", xyz=(8.0, 4.0, 3.0), restraint=(True, True, True, False, False, False)),
            Node(id="N3", xyz=(4.0, 0.0, 3.0), restraint=(True, True, True, False, False, False)),
            Node(id="N4", xyz=(4.0, 8.0, 3.0), restraint=(True, True, True, False, False, False)),
            Node(id="N5", xyz=(4.0, 4.0, 0.0), restraint=(True, True, True, True, True, True)),
        ],
        members=[
            Member(
                id="M1",
                i_node="N0",
                j_node="N1",
                section_id="PIPE114x6",
                role="truss",
                local_axes=compute_csi_axes((4.0, 4.0, 3.0), (0.0, 4.0, 3.0)),
            ),
            Member(
                id="M2",
                i_node="N0",
                j_node="N2",
                section_id="PIPE114x6",
                role="truss",
                local_axes=compute_csi_axes((4.0, 4.0, 3.0), (8.0, 4.0, 3.0)),
            ),
            Member(
                id="M3",
                i_node="N0",
                j_node="N3",
                section_id="PIPE114x6",
                role="truss",
                local_axes=compute_csi_axes((4.0, 4.0, 3.0), (4.0, 0.0, 3.0)),
            ),
            Member(
                id="M4",
                i_node="N0",
                j_node="N4",
                section_id="PIPE114x6",
                role="truss",
                local_axes=compute_csi_axes((4.0, 4.0, 3.0), (4.0, 8.0, 3.0)),
            ),
            Member(
                id="M5",
                i_node="N0",
                j_node="N5",
                section_id="PIPE114x6",
                role="brace",
                local_axes=compute_csi_axes((4.0, 4.0, 3.0), (4.0, 4.0, 0.0)),
            ),
        ],
        results=UsmResults(
            node_displacements={
                case_name: {
                    "N0": DisplacementResult(u1=0.005, u2=-0.002, u3=-0.008, r1=0.0, r2=0.0, r3=0.0),
                    "N1": DisplacementResult(u1=0.0, u2=0.0, u3=0.0, r1=0.0, r2=0.0, r3=0.0),
                    "N2": DisplacementResult(u1=0.0, u2=0.0, u3=0.0, r1=0.0, r2=0.0, r3=0.0),
                    "N3": DisplacementResult(u1=0.0, u2=0.0, u3=0.0, r1=0.0, r2=0.0, r3=0.0),
                    "N4": DisplacementResult(u1=0.0, u2=0.0, u3=0.0, r1=0.0, r2=0.0, r3=0.0),
                    "N5": DisplacementResult(u1=0.0, u2=0.0, u3=0.0, r1=0.0, r2=0.0, r3=0.0),
                }
            },
            member_forces={
                case_name: {
                    "M1": MemberForceResult(
                        stations=[0.0, 4.0],
                        p=[-120.0, -120.0],
                        v2=[0.0, 0.0],
                        v3=[0.0, 0.0],
                        t=[0.0, 0.0],
                        m2=[0.0, 0.0],
                        m3=[0.0, 0.0],
                    ),
                    "M2": MemberForceResult(
                        stations=[0.0, 4.0],
                        p=[-120.0, -120.0],
                        v2=[0.0, 0.0],
                        v3=[0.0, 0.0],
                        t=[0.0, 0.0],
                        m2=[0.0, 0.0],
                        m3=[0.0, 0.0],
                    ),
                    "M3": MemberForceResult(
                        stations=[0.0, 4.0],
                        p=[80.0, 80.0],
                        v2=[0.0, 0.0],
                        v3=[0.0, 0.0],
                        t=[0.0, 0.0],
                        m2=[0.0, 0.0],
                        m3=[0.0, 0.0],
                    ),
                    "M4": MemberForceResult(
                        stations=[0.0, 4.0],
                        p=[80.0, 80.0],
                        v2=[0.0, 0.0],
                        v3=[0.0, 0.0],
                        t=[0.0, 0.0],
                        m2=[0.0, 0.0],
                        m3=[0.0, 0.0],
                    ),
                    "M5": MemberForceResult(
                        stations=[0.0, 3.0],
                        p=[-50.0, -50.0],
                        v2=[0.0, 0.0],
                        v3=[0.0, 0.0],
                        t=[0.0, 0.0],
                        m2=[0.0, 0.0],
                        m3=[0.0, 0.0],
                    ),
                }
            },
        ),
    )


def test_load_vtu_mesh_and_warp_submodel(tmp_path: Path) -> None:
    vtu_path = _write_synthetic_joint_vtu(tmp_path / "joint.vtu")
    mesh = load_vtu_mesh(vtu_path)

    assert isinstance(mesh, pv.UnstructuredGrid)
    assert mesh.n_points > 0
    assert mesh.n_cells > 0
    assert "U_mm" in mesh.point_data
    assert "U_mag_mm" in mesh.point_data
    assert "Mises_MPa" in mesh.cell_data
    assert "PEEQ" in mesh.cell_data

    warped_auto = _warp_submodel(mesh)
    assert not np.allclose(warped_auto.points, mesh.points)

    warped_fixed = _warp_submodel(mesh, deform_scale=10.0)
    expected_pts = mesh.points + 10.0 * mesh.point_data["U_mm"]
    assert np.allclose(warped_fixed.points, expected_pts, atol=1e-4)

    with pytest.raises(FileNotFoundError):
        load_vtu_mesh(tmp_path / "missing.vtu")


def test_render_abaqus_joint_snapshot_dark_and_white_themes(tmp_path: Path) -> None:
    vtu_path = _write_synthetic_joint_vtu(tmp_path / "joint.vtu")

    dark_png = render_abaqus_joint_snapshot(
        vtu_path,
        tmp_path / "joint_dark.png",
        scalar="Mises_MPa",
        background_color="#11161f",
        width=800,
        height=600,
        title="焊接空心球节点 Mises 应力云图",
        subtitle="Abaqus 2025 | Unit: MPa",
    )
    assert dark_png.is_file()
    with Image.open(dark_png) as im:
        assert im.size == (800, 600)
        dark_arr = np.asarray(im)
        assert dark_arr.std() > 5.0
        # Dark background bottom-right corner should remain dark
        assert float(dark_arr[-12, -12].mean()) < 60.0

    white_png = render_abaqus_joint_snapshot(
        vtu_path,
        tmp_path / "joint_white.png",
        scalar="PEEQ",
        background_color="white",
        width=800,
        height=600,
        title="等效塑性应变 PEEQ 分布",
    )
    assert white_png.is_file()
    with Image.open(white_png) as im:
        assert im.size == (800, 600)
        white_arr = np.asarray(im)
        assert white_arr.std() > 5.0
        # White background corner should be bright white (~255)
        assert float(white_arr[-12, -12].mean()) > 235.0

    disp_png = render_abaqus_joint_snapshot(
        vtu_path,
        tmp_path / "joint_disp.png",
        scalar="U_mag_mm",
        background_color="#11161f",
        width=640,
        height=480,
    )
    assert disp_png.is_file()
    with Image.open(disp_png) as im:
        assert im.size == (640, 480)
        assert np.asarray(im).std() > 5.0


def test_render_global_local_comparison_composite_png(tmp_path: Path) -> None:
    vtu_path = _write_synthetic_joint_vtu(tmp_path / "joint_submodel.vtu")
    model = _sample_truss_joint_model()
    spec = extract_joint_handoff(model, "N0", "ULS_1.3D_1.5L")

    out_png = render_global_local_comparison(
        model,
        spec,
        vtu_path,
        tmp_path / "global_local_cmp.png",
        options=DisplayOptions(mode=ViewerMode.DEFORMED, background_color="#11161f"),
        scalar="Mises_MPa",
        panel_size=(900, 680),
        title="整体-局部子模型联合对比分析",
    )
    assert out_png.is_file()
    with Image.open(out_png) as im:
        assert im.size == (1800, 680)
        arr = np.asarray(im)
        assert arr.shape == (680, 1800, 3)
        assert arr.std() > 8.0
        # Both left (global) and right (local) halves must be non-blank
        left_half = arr[:, :900]
        right_half = arr[:, 900:]
        assert left_half.std() > 5.0
        assert right_half.std() > 5.0

    white_cmp = render_global_local_comparison(
        model,
        spec,
        vtu_path,
        tmp_path / "global_local_white.png",
        options=DisplayOptions(mode=ViewerMode.DEFORMED, background_color="white"),
        scalar="U_mag_mm",
        panel_size=(900, 680),
    )
    assert white_cmp.is_file()
    with Image.open(white_cmp) as im:
        assert im.size == (1800, 680)
        w_arr = np.asarray(im)
        assert float(w_arr[20, 20].mean()) > 235.0
        assert float(w_arr[20, -20].mean()) > 235.0


def test_draw_node_callout_light_and_dark_themes() -> None:
    light_canvas = np.full((480, 640, 3), 255, dtype=np.uint8)
    annotated_light = _draw_node_callout(light_canvas, (260.0, 220.0), "N_016", light_theme=True)
    assert annotated_light.shape == (480, 640, 3)
    assert float(annotated_light[20, 20].mean()) > 250.0
    assert float(annotated_light[220, 260].mean()) < 200.0
    assert int(np.count_nonzero(np.any(annotated_light != light_canvas, axis=2))) > 80

    dark_canvas = np.full((480, 640, 3), 17, dtype=np.uint8)
    annotated_dark = _draw_node_callout(dark_canvas, (40.0, 44.0), "N_999", light_theme=False)
    assert annotated_dark.shape == (480, 640, 3)
    assert float(annotated_dark[20, 20].mean()) < 25.0
    assert int(np.count_nonzero(np.any(annotated_dark != dark_canvas, axis=2))) > 80
