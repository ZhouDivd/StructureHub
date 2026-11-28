"""Tests for ``structai.runners.cad_bridge`` driving ``structai-cad.exe``."""

from __future__ import annotations

from pathlib import Path

import pytest

from structai.runners.cad_bridge import cad_to_usm_model, find_cad_cli, inspect_cad


def _write_minimal_ascii_dxf(path: Path) -> None:
    """Write a minimal valid R2000-style ASCII DXF with a 6m beam and 4m columns."""
    lines = [
        "0", "SECTION",
        "2", "HEADER",
        "9", "$INSUNITS",
        "70", "4",  # millimeters
        "0", "ENDSEC",
        "0", "SECTION",
        "2", "ENTITIES",
        # Beam at Z=0 (0,0)->(6000,0) on layer S-BEAM
        "0", "LINE", "8", "S-BEAM",
        "10", "0.0", "20", "0.0", "30", "0.0",
        "11", "6000.0", "21", "0.0", "31", "0.0",
        # Text label for section near midpoint
        "0", "TEXT", "8", "S-BEAM",
        "10", "3000.0", "20", "200.0", "30", "0.0",
        "40", "200.0",
        "1", "H400x200x8x12",
        "0", "ENDSEC",
        "0", "EOF",
    ]
    path.write_text("\n".join(lines) + "\n", encoding="ascii")


def test_cad_bridge_inspect_and_convert(tmp_path: Path) -> None:
    try:
        find_cad_cli()
    except FileNotFoundError:
        pytest.skip("structai-cad.exe not built")

    dxf_path = tmp_path / "mini_beam.dxf"
    out_3dm = tmp_path / "mini_beam.3dm"
    out_usm = tmp_path / "mini_beam.usm.json"
    _write_minimal_ascii_dxf(dxf_path)

    info = inspect_cad(dxf_path)
    assert info["ok"] is True
    assert info["applied_scale_to_meters"] == pytest.approx(0.001)
    assert len(info["lines"]) == 1
    assert info["texts"][0]["text"] == "H400x200x8x12"

    model, summary = cad_to_usm_model(
        dxf_path,
        out_usm=out_usm,
        out_3dm=out_3dm,
        elevation_m=3.5,
    )
    assert summary["ok"] is True
    assert out_3dm.is_file() and out_3dm.stat().st_size > 100
    assert out_usm.is_file()
    assert len(model.members) == 1
    assert model.members[0].role == "beam"
    assert model.members[0].section_id == "H400x200x8x12"
    assert model.nodes[0].xyz[2] == pytest.approx(3.5)


def test_extruded_eccentric_beams_extend_to_meet_host_girder() -> None:
    from structai.usm.axes import compute_csi_axes
    from structai.usm.schema import Material, Member, Node, Section
    from structai.viewer.scene import build_extruded_members_mesh

    n_map = {
        "N1": Node(id="N1", xyz=(0.0, 0.0, 0.0)),
        "N2": Node(id="N2", xyz=(8.0, 0.0, 0.0)),
        "N3": Node(id="N3", xyz=(0.0, -5.0, 0.0)),
    }
    sec_map = {
        "300x1000": Section(
            id="300x1000", shape="rect", dims={"b": 0.30, "h": 1.00}, material_id="C35"
        )
    }
    ax_h = compute_csi_axes((0.0, 0.0, 0.0), (8.0, 0.0, 0.0), 0.0)
    ax_v = compute_csi_axes((0.0, -5.0, 0.0), (0.0, 0.0, 0.0), 0.0)
    # Horizontal host beam along Y=0 shifted +0.45m in +Y (local e3 = -Y -> offset_local[2] = -0.45)
    m_host = Member(
        id="B_HOST",
        i_node="N1",
        j_node="N2",
        section_id="300x1000",
        role="beam",
        local_axes=ax_h,
        offset_local=(0.0, 0.0, -0.45),
    )
    # Incoming vertical beam ending at shared node N1 (0, 0, 0)
    m_sec = Member(
        id="B_SEC",
        i_node="N3",
        j_node="N1",
        section_id="300x1000",
        role="beam",
        local_axes=ax_v,
    )
    mesh = build_extruded_members_mesh([m_host, m_sec], n_map, sec_map)
    assert mesh is not None
    # Vertices 8..15 belong to B_SEC: its top end should extend +0.45m to meet B_HOST centerline at Y=0.45
    b_sec_pts = mesh.points[8:16]
    assert float(b_sec_pts[:, 1].max()) == pytest.approx(0.45, abs=1e-4)
