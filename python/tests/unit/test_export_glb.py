"""Unit tests for glTF 2.0 binary (.glb) export and walkthrough payload generation."""

from __future__ import annotations

import json
import struct
from pathlib import Path
from typing import Any

import numpy as np

from structai.export.export_glb import build_walkthrough_payload, export_usm_to_glb
from structai.usm import (
    Area,
    ConcreteDesignResult,
    Material,
    Member,
    MemberForceResult,
    Meta,
    Node,
    Section,
    SteelDesignResult,
    UsmModel,
    UsmResults,
    compute_csi_axes,
)


def _parse_glb(data: bytes) -> tuple[dict[str, Any], bytes]:
    """Parse and validate a GLB binary payload, returning ``(gltf_json, bin_bytes)``."""
    assert len(data) >= 20, "GLB smaller than minimum header + JSON chunk header"
    magic, version, total_len = struct.unpack_from("<III", data, 0)
    assert magic == 0x46546C67, f"Invalid GLB magic: {magic:#x}"
    assert data[:4] == b"glTF"
    assert version == 2
    assert total_len == len(data)

    json_len, json_type = struct.unpack_from("<II", data, 12)
    assert json_type == 0x4E4F534A  # b"JSON"
    assert json_len % 4 == 0
    json_end = 20 + json_len
    assert json_end <= len(data)
    gltf = json.loads(data[20:json_end].decode("utf-8"))

    bin_bytes = b""
    if json_end < len(data):
        bin_len, bin_type = struct.unpack_from("<II", data, json_end)
        assert bin_type == 0x004E4942  # b"BIN\x00"
        assert bin_len % 4 == 0
        bin_start = json_end + 8
        bin_end = bin_start + bin_len
        assert bin_end == len(data)
        bin_bytes = data[bin_start:bin_end]
        assert gltf["buffers"][0]["byteLength"] == len(bin_bytes)

    return gltf, bin_bytes


def _read_accessor_vec3(gltf: dict[str, Any], bin_bytes: bytes, acc_idx: int) -> np.ndarray:
    acc = gltf["accessors"][acc_idx]
    bv = gltf["bufferViews"][acc["bufferView"]]
    assert acc["componentType"] == 5126  # FLOAT
    assert acc["type"] == "VEC3"
    start = bv["byteOffset"] + acc.get("byteOffset", 0)
    byte_len = acc["count"] * 12
    assert start % 4 == 0
    assert start + byte_len <= len(bin_bytes)
    assert byte_len <= bv["byteLength"]
    arr = np.frombuffer(bin_bytes, dtype="<f4", count=acc["count"] * 3, offset=start).reshape(-1, 3)
    return arr


def _make_mixed_building_model(*, with_results: bool = True) -> UsmModel:
    """Build a 2x1 bay, 2-story mixed steel/concrete building with slab, wall, pipe, and other member."""
    materials = [
        Material(id="Q355B", type="steel", grade="Q355B", e=2.06e8, nu=0.3, density=78.5, fy=355e3),
        Material(id="C30", type="concrete", grade="C30", e=3.0e7, nu=0.2, density=25.0, fc=14.3e3),
        Material(id="TIMBER", type="other", grade="GL24", e=1.1e7, nu=0.3, density=5.0),
    ]
    sections = [
        Section(
            id="HN400x200x8x13",
            shape="i_section",
            dims={"h": 0.40, "bf": 0.20, "tw": 0.008, "tf": 0.013},
            material_id="Q355B",
        ),
        Section(
            id="PIPE219x8",
            shape="pipe",
            dims={"od": 0.219, "tw": 0.008},
            material_id="Q355B",
        ),
        Section(
            id="C500x500",
            shape="rect",
            dims={"h": 0.50, "b": 0.50},
            material_id="C30",
        ),
        Section(
            id="B300x600",
            shape="rect",
            dims={"h": 0.60, "b": 0.30},
            material_id="C30",
        ),
        Section(
            id="T200x200",
            shape="rect",
            dims={"h": 0.20, "b": 0.20},
            material_id="TIMBER",
        ),
    ]

    # Grid: X = [0, 6, 12], Y = [0, 6], Z = [0, 4, 8]
    nodes: list[Node] = []
    node_xyz: dict[str, tuple[float, float, float]] = {}
    for iz, z in enumerate((0.0, 4.0, 8.0)):
        for iy, y in enumerate((0.0, 6.0)):
            for ix, x in enumerate((0.0, 6.0, 12.0)):
                nid = f"N_{ix}_{iy}_{iz}"
                restraint = (True, True, True, True, True, True) if iz == 0 else (False,) * 6
                nodes.append(Node(id=nid, xyz=(x, y, z), restraint=restraint))
                node_xyz[nid] = (x, y, z)

    def _mem(mid: str, i_id: str, j_id: str, sec_id: str, role: str) -> Member:
        axes = compute_csi_axes(node_xyz[i_id], node_xyz[j_id], 0.0)
        return Member(id=mid, i_node=i_id, j_node=j_id, section_id=sec_id, role=role, local_axes=axes)

    members: list[Member] = []
    # Concrete columns on all 6 grid points across both stories
    for iz in (0, 1):
        for iy in (0, 1):
            for ix in (0, 1, 2):
                members.append(
                    _mem(
                        f"COL_{ix}_{iy}_{iz+1}",
                        f"N_{ix}_{iy}_{iz}",
                        f"N_{ix}_{iy}_{iz+1}",
                        "C500x500",
                        "column",
                    )
                )

    # Steel I-section beams on Story1 & Story2 along X
    members.append(_mem("SB_CRIT", "N_0_0_1", "N_1_0_1", "HN400x200x8x13", "beam"))
    members.append(_mem("SB_LOW", "N_1_0_1", "N_2_0_1", "HN400x200x8x13", "beam"))
    members.append(_mem("SB_TOP1", "N_0_0_2", "N_1_0_2", "HN400x200x8x13", "beam"))
    members.append(_mem("SB_TOP2", "N_1_0_2", "N_2_0_2", "HN400x200x8x13", "beam"))

    # Steel pipe diagonal brace in bay 1
    members.append(_mem("BR_PIPE", "N_0_0_0", "N_1_0_1", "PIPE219x8", "brace"))

    # Concrete beam along Y
    members.append(_mem("CB_Y1", "N_1_0_1", "N_1_1_1", "B300x600", "beam"))

    # Other-material tie beam
    members.append(_mem("OT_1", "N_0_1_2", "N_1_1_2", "T200x200", "other"))

    # Slabs on Story1 and Story2 + Shear wall on Y=6 bay 2 Story1
    areas = [
        Area(
            id="SLAB_1A",
            node_ids=["N_0_0_1", "N_1_0_1", "N_1_1_1", "N_0_1_1"],
            type="slab",
            thickness=0.15,
            material_id="C30",
            section_id="SLAB150",
        ),
        Area(
            id="SLAB_1B",
            node_ids=["N_1_0_1", "N_2_0_1", "N_2_1_1", "N_1_1_1"],
            type="slab",
            thickness=0.15,
            material_id="C30",
            section_id="SLAB150",
        ),
        Area(
            id="SLAB_2A",
            node_ids=["N_0_0_2", "N_1_0_2", "N_1_1_2", "N_0_1_2"],
            type="slab",
            thickness=0.12,
            material_id="C30",
            section_id="SLAB120",
        ),
        Area(
            id="WALL_1",
            node_ids=["N_1_1_0", "N_2_1_0", "N_2_1_1", "N_1_1_1"],
            type="wall",
            thickness=0.25,
            material_id="C30",
            section_id="WALL250",
        ),
    ]

    results: UsmResults | None = None
    if with_results:
        results = UsmResults(
            member_forces={
                "DEAD": {
                    "COL_0_0_1": MemberForceResult(
                        stations=[0.0, 2.0, 4.0],
                        p=[-1200.0, -1200.0, -1200.0],
                        v2=[10.0, 10.0, 10.0],
                        v3=[5.0, 5.0, 5.0],
                        t=[0.0, 0.0, 0.0],
                        m2=[20.0, 0.0, -20.0],
                        m3=[40.0, 0.0, -40.0],
                    ),
                    "CB_Y1": MemberForceResult(
                        stations=[0.0, 3.0, 6.0],
                        p=[0.0, 0.0, 0.0],
                        v2=[60.0, 0.0, -60.0],
                        v3=[0.0, 0.0, 0.0],
                        t=[0.0, 0.0, 0.0],
                        m2=[0.0, 0.0, 0.0],
                        m3=[-120.0, 95.0, -120.0],
                    ),
                }
            },
            steel_design={
                "SB_CRIT": SteelDesignResult(pmm_combo="ULS_1", pmm_ratio=0.96, status="OK"),
                "SB_LOW": SteelDesignResult(pmm_combo="ULS_1", pmm_ratio=0.22, status="OK"),
                "SB_TOP1": SteelDesignResult(pmm_combo="ULS_1", pmm_ratio=0.88, status="OK"),
                "SB_TOP2": SteelDesignResult(pmm_combo="ULS_1", pmm_ratio=0.45, status="OK"),
                "BR_PIPE": SteelDesignResult(pmm_combo="ULS_1", pmm_ratio=0.61, status="OK"),
            },
            concrete_design={
                "COL_0_0_1": ConcreteDesignResult(
                    role="column",
                    governing_combo="ULS_1",
                    as_col_cm2=32.0,
                    pmm_ratio=0.65,
                ),
                "CB_Y1": ConcreteDesignResult(
                    role="beam",
                    governing_combo="ULS_1",
                    as_top_cm2=14.2,
                    as_bot_cm2=10.8,
                    av_maj_cm2_per_m=6.0,
                ),
            },
        )

    return UsmModel(
        meta=Meta(project="MixedWalkthroughTest"),
        materials=materials,
        sections=sections,
        nodes=nodes,
        members=members,
        areas=areas,
        results=results,
    )


def test_export_glb_structure_accessors_and_materials(tmp_path: Path) -> None:
    model = _make_mixed_building_model(with_results=True)
    out_file = tmp_path / "中文目录" / "mixed_building.glb"

    summary = export_usm_to_glb(model, out_file)

    assert out_file.exists()
    raw = out_file.read_bytes()
    assert summary["path"] == str(out_file)
    assert summary["file_size_bytes"] == len(raw)
    assert summary["mesh_count"] == 6  # Steel, Concrete, Other, Slabs, Walls, DC_Heatmap
    assert summary["triangle_count"] > 0
    assert summary["vertex_count"] == summary["triangle_count"] * 3
    assert set(summary["nodes"]) == {
        "Steel_Members",
        "Concrete_Members",
        "Other_Members",
        "Concrete_Slabs",
        "Concrete_Walls",
        "DC_Heatmap",
    }

    gltf, bin_bytes = _parse_glb(raw)
    assert gltf["asset"]["version"] == "2.0"
    assert len(gltf["meshes"]) == summary["mesh_count"]
    assert len(gltf["nodes"]) == summary["mesh_count"]

    # Validate every accessor's byte range, min/max bounds, and unit normals
    total_tris_in_glb = 0
    for mesh_def in gltf["meshes"]:
        prim = mesh_def["primitives"][0]
        assert prim["mode"] == 4  # TRIANGLES
        attrs = prim["attributes"]
        pos = _read_accessor_vec3(gltf, bin_bytes, attrs["POSITION"])
        nrm = _read_accessor_vec3(gltf, bin_bytes, attrs["NORMAL"])
        assert pos.shape == nrm.shape
        assert pos.shape[0] % 3 == 0
        assert np.all(np.isfinite(pos))
        assert np.all(np.isfinite(nrm))

        pos_acc = gltf["accessors"][attrs["POSITION"]]
        np.testing.assert_allclose(pos_acc["min"], np.min(pos, axis=0), atol=1e-5)
        np.testing.assert_allclose(pos_acc["max"], np.max(pos, axis=0), atol=1e-5)

        nrm_lens = np.linalg.norm(nrm, axis=1)
        np.testing.assert_allclose(nrm_lens, 1.0, atol=1e-4)

        node_name = mesh_def["name"]
        mesh_tris = pos.shape[0] // 3
        total_tris_in_glb += mesh_tris

        # Verify tri_ranges cover every triangle contiguously with 4-element tuples
        ranges = summary["tri_ranges"][node_name]
        assert len(ranges) > 0
        cursor = 0
        for start_tri, tri_count, etype, eid in ranges:
            assert start_tri == cursor
            assert tri_count > 0
            assert etype in ("member", "area")
            assert isinstance(eid, str) and eid
            cursor += tri_count
        assert cursor == mesh_tris

        if node_name == "Steel_Members":
            steel_by_id = {eid: c for _, c, _, eid in ranges}
            # Fine I-section: 18 quads -> 36 tris; 16-segment pipe: 16 quads + 2 caps -> 60 tris
            assert steel_by_id["SB_CRIT"] == 36
            assert steel_by_id["BR_PIPE"] == 60
            # Stable sorting guarantees exactly one contiguous range per member
            assert len(ranges) == len(steel_by_id)

        if node_name == "DC_Heatmap":
            assert "COLOR_0" in attrs
            cols = _read_accessor_vec3(gltf, bin_bytes, attrs["COLOR_0"])
            assert cols.shape == pos.shape
            assert np.all((cols >= 0.0) & (cols <= 1.0))

            # Compare vertex colors of SB_CRIT (D/C=0.96, red) vs SB_LOW (D/C=0.22, greenish)
            by_id = {eid: (s, c) for s, c, _, eid in ranges}
            crit_s, _ = by_id["SB_CRIT"]
            low_s, _ = by_id["SB_LOW"]
            crit_rgb = cols[crit_s * 3]
            low_rgb = cols[low_s * 3]
            assert crit_rgb[0] > crit_rgb[1]  # Red channel dominates on critical member
            assert low_rgb[1] > low_rgb[0]  # Green channel dominates on low-utilization member
        else:
            assert "COLOR_0" not in attrs

    assert total_tris_in_glb == summary["triangle_count"]

    # Check PBR material properties
    mat_by_name = {m["name"]: m for m in gltf["materials"]}
    steel_pbr = mat_by_name["Steel_Members_Mat"]["pbrMetallicRoughness"]
    assert steel_pbr["metallicFactor"] == 0.78
    assert steel_pbr["roughnessFactor"] == 0.32
    assert mat_by_name["Concrete_Slabs_Mat"].get("doubleSided") is True


def test_export_glb_flags_and_no_results(tmp_path: Path) -> None:
    model = _make_mixed_building_model(with_results=False)
    out_file = tmp_path / "no_results.glb"

    summary = export_usm_to_glb(
        model,
        out_file,
        include_slabs=False,
        include_walls=False,
        include_dc_colors=True,
    )
    assert "Concrete_Slabs" not in summary["nodes"]
    assert "Concrete_Walls" not in summary["nodes"]
    assert "DC_Heatmap" not in summary["nodes"]
    assert set(summary["nodes"]) == {"Steel_Members", "Concrete_Members", "Other_Members"}

    # Even with results, include_dc_colors=False omits DC_Heatmap
    model_res = _make_mixed_building_model(with_results=True)
    out_file2 = tmp_path / "no_dc.glb"
    summary2 = export_usm_to_glb(model_res, out_file2, include_dc_colors=False)
    assert "DC_Heatmap" not in summary2["nodes"]
    assert summary2["mesh_count"] == 5


def test_coordinate_transform_and_outward_normals(tmp_path: Path) -> None:
    """Verify USM Z-up (x, y, z) -> glTF Y-up (x, z, -y) and outward triangle normals on a single column."""
    n1 = Node(id="N1", xyz=(2.0, 3.0, 0.0), restraint=(True,) * 6)
    n2 = Node(id="N2", xyz=(2.0, 3.0, 4.0))
    axes = compute_csi_axes(n1.xyz, n2.xyz, 0.0)
    model = UsmModel(
        meta=Meta(project="SingleColumn"),
        materials=[Material(id="C30", type="concrete", grade="C30", e=3e7, nu=0.2, density=25.0)],
        sections=[Section(id="C400", shape="rect", dims={"h": 0.4, "b": 0.4}, material_id="C30")],
        nodes=[n1, n2],
        members=[
            Member(
                id="C1",
                i_node="N1",
                j_node="N2",
                section_id="C400",
                role="column",
                local_axes=axes,
            )
        ],
    )
    out_file = tmp_path / "col.glb"
    export_usm_to_glb(model, out_file)
    gltf, bin_bytes = _parse_glb(out_file.read_bytes())

    prim = gltf["meshes"][0]["primitives"][0]
    pos = _read_accessor_vec3(gltf, bin_bytes, prim["attributes"]["POSITION"])
    nrm = _read_accessor_vec3(gltf, bin_bytes, prim["attributes"]["NORMAL"])

    # Expected glTF Y-up box bounds: x in [1.8, 2.2], y in [0.0, 4.0], z in [-3.2, -2.8]
    np.testing.assert_allclose(np.min(pos, axis=0), [1.8, 0.0, -3.2], atol=1e-4)
    np.testing.assert_allclose(np.max(pos, axis=0), [2.2, 4.0, -2.8], atol=1e-4)

    # Every triangle face normal must point outward from box center (2.0, 2.0, -3.0)
    center = np.array([2.0, 2.0, -3.0], dtype=np.float32)
    tri_centers = pos.reshape(-1, 3, 3).mean(axis=1)
    tri_normals = nrm.reshape(-1, 3, 3)[:, 0, :]
    dots = np.sum((tri_centers - center) * tri_normals, axis=1)
    assert np.all(dots > 0.0), f"Found inward-facing normals: {dots}"


def test_walkthrough_payload_metadata_colliders_and_targets() -> None:
    model = _make_mixed_building_model(with_results=True)
    glb_bytes, meta = build_walkthrough_payload(model)

    # Ensure strictly JSON-serializable and GLB valid
    serialized = json.dumps(meta)
    assert len(serialized) > 100
    gltf, _ = _parse_glb(glb_bytes)
    assert len(gltf["meshes"]) == 6

    assert meta["project"] == "MixedWalkthroughTest"
    assert meta["has_results"] is True
    assert len(meta["bounds_yup"]["min"]) == 3
    assert len(meta["bounds_yup"]["max"]) == 3

    # Stories: Ground (z=0), Story1 (z=4), Story2 (z=8)
    story_names = [s["name"] for s in meta["stories"]]
    assert "Ground" in story_names
    assert "Story1" in story_names
    assert "Story2" in story_names

    # Colliders: 12 concrete columns + 1 shear wall = 13 AABBs
    assert len(meta["colliders"]) == 13
    for x0, x1, y0, y1, z0, z1 in meta["colliders"]:
        assert x0 < x1 and y0 < y1 and z0 < z1

    # Every story spawn point has eye height z_m + 1.65 and does NOT sit inside any collider!
    for st in meta["stories"]:
        sx, sy, sz = st["spawn_yup"]
        assert abs(sy - (st["z_m"] + 1.65)) < 1e-3
        for x0, x1, y0, y1, z0, z1 in meta["colliders"]:
            if y0 <= sy <= y1:
                inside_xz = (x0 - 0.1) <= sx <= (x1 + 0.1) and (z0 - 0.1) <= sz <= (z1 + 0.1)
                assert not inside_xz, f"Spawn {st['spawn_yup']} overlaps collider {[x0, x1, y0, y1, z0, z1]}"

    # Slab floors: 3 slabs with x0 < x1, z0 < z1
    assert len(meta["slab_floors"]) == 3
    for x0, x1, z0, z1, y_top in meta["slab_floors"]:
        assert x0 < x1 and z0 < z1
        assert y_top in (4.0, 8.0)

    # Minimap has an entry for every story with lines, cols, and plan bounds
    for st_name in story_names:
        mm = meta["minimap"]["stories"][st_name]
        assert len(mm["bounds"]) == 4
        assert mm["bounds"][0] == 0.0 and mm["bounds"][1] == 12.0
        assert mm["bounds"][2] == 0.0 and mm["bounds"][3] == 6.0
        assert len(mm["cols"]) == 6
    assert len(meta["minimap"]["stories"]["Story1"]["lines"]) >= 3

    # Entities metadata
    assert "member:SB_CRIT" in meta["entities"]
    assert meta["entities"]["member:SB_CRIT"]["dc"] == 0.96
    assert meta["entities"]["member:SB_CRIT"]["rebar_label"] is None
    assert meta["entities"]["member:CB_Y1"]["dc"] is None
    assert meta["entities"]["member:CB_Y1"]["rebar_label"] is not None
    assert "area:SLAB_1A" in meta["entities"]
    assert meta["entities"]["area:SLAB_1A"]["thickness_mm"] == 150.0

    # Walkthrough tri_ranges use compact 3-element [start_tri, count, entity_key]
    for node_name, ranges in meta["tri_ranges"].items():
        assert len(ranges) > 0
        for start, count, key in ranges:
            assert isinstance(start, int) and count > 0
            assert key in meta["entities"], f"{key} from {node_name} missing in entities"

    # Inspection targets prioritize steel members with D/C > 0.85 first
    targets = meta["inspection_targets"]
    assert 1 <= len(targets) <= 12
    assert targets[0]["entity_key"] == "member:SB_CRIT"
    assert targets[1]["entity_key"] == "member:SB_TOP1"
    for t in targets:
        assert len(t["pos_yup"]) == 3
        assert isinstance(t["score"], float)
        assert t["reason"]


def test_walkthrough_payload_without_results_still_generates_targets() -> None:
    model = _make_mixed_building_model(with_results=False)
    glb_bytes, meta = build_walkthrough_payload(model)

    assert len(glb_bytes) > 0
    assert meta["has_results"] is False
    assert "DC_Heatmap" not in meta["tri_ranges"]
    assert 1 <= len(meta["inspection_targets"]) <= 12
    # All entities have dc=None when unanalyzed
    assert meta["entities"]["member:SB_CRIT"]["dc"] is None


def test_empty_model_exports_valid_glb(tmp_path: Path) -> None:
    model = UsmModel(meta=Meta(project="EmptyModel"))
    out_file = tmp_path / "empty.glb"

    summary = export_usm_to_glb(model, out_file)
    assert summary["mesh_count"] == 0
    assert summary["triangle_count"] == 0
    assert summary["vertex_count"] == 0
    assert summary["nodes"] == []

    gltf, bin_bytes = _parse_glb(out_file.read_bytes())
    assert gltf["asset"]["version"] == "2.0"
    assert bin_bytes == b""

    glb_bytes, meta = build_walkthrough_payload(model)
    assert len(glb_bytes) == summary["file_size_bytes"]
    assert len(meta["stories"]) == 1
    assert meta["inspection_targets"] == []
