"""Unit tests for USM SceneAsset schema, scene asset converter, GLB parser, and physics extractor."""

from __future__ import annotations

import json
import math
import struct
import subprocess
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import pyvista as pv
from pydantic import ValidationError

import structai.export as export_pkg
from structai.export import (
    build_walkthrough_payload,
    convert_scene_file_to_glb,
    extract_scene_asset_walkthrough_physics,
    find_structai_cad_exe,
    import_scene_asset_to_usm,
    inspect_glb_metadata,
    read_glb_triangles_and_colors_yup,
    read_glb_triangles_yup,
    resolve_scene_asset_path,
)
from structai.usm import (
    Combination,
    LoadPattern,
    Loads,
    Material,
    Member,
    Meta,
    Node,
    SceneAsset,
    Section,
    UsmModel,
    assert_valid_usm,
    compute_csi_axes,
    load_usm,
    save_usm,
    validate_usm,
)


def _sample_usm_model() -> UsmModel:
    axes = compute_csi_axes((0.0, 0.0, 0.0), (0.0, 0.0, 3.6))
    return UsmModel(
        meta=Meta(project="SceneAssetTest", source="unit_test"),
        materials=[Material(id="C30", type="concrete", grade="C30", e=3.0e7, nu=0.2, density=25.0)],
        sections=[Section(id="COL", shape="rect", dims={"b": 0.5, "h": 0.5}, material_id="C30")],
        nodes=[
            Node(id="N1", xyz=(0.0, 0.0, 0.0), restraint=(True, True, True, True, True, True)),
            Node(id="N2", xyz=(0.0, 0.0, 3.6)),
        ],
        members=[
            Member(
                id="M1",
                i_node="N1",
                j_node="N2",
                section_id="COL",
                role="column",
                local_axes=axes,
            )
        ],
        load_patterns=[LoadPattern(id="DEAD", type="dead", self_weight_factor=1.0)],
        loads=Loads(),
        combinations=[Combination(id="COMB1", factors={"DEAD": 1.3})],
    )


def _write_custom_glb(
    path: Path,
    positions: np.ndarray,
    indices: np.ndarray | None = None,
    *,
    index_component_type: int = 5123,
    node_spec: dict[str, Any] | None = None,
    parent_spec: dict[str, Any] | None = None,
    node_name: str = "TestNode",
) -> Path:
    """Build a minimal standards-compliant glTF 2.0 binary (.glb) for parser tests."""
    pos_arr = np.ascontiguousarray(positions, dtype="<f4")
    bin_parts: list[bytes] = [pos_arr.tobytes()]
    cursor = len(bin_parts[0])

    buffer_views: list[dict[str, Any]] = [
        {"buffer": 0, "byteOffset": 0, "byteLength": cursor, "target": 34962}
    ]
    accessors: list[dict[str, Any]] = [
        {
            "bufferView": 0,
            "byteOffset": 0,
            "componentType": 5126,
            "count": int(pos_arr.shape[0]),
            "type": "VEC3",
            "min": [float(v) for v in np.min(pos_arr, axis=0)],
            "max": [float(v) for v in np.max(pos_arr, axis=0)],
        }
    ]

    prim: dict[str, Any] = {"attributes": {"POSITION": 0}, "mode": 4}
    if indices is not None:
        pad = (4 - (cursor % 4)) % 4
        if pad:
            bin_parts.append(b"\x00" * pad)
            cursor += pad
        dtype = "<u2" if index_component_type == 5123 else "<u4"
        idx_arr = np.ascontiguousarray(indices.reshape(-1), dtype=dtype)
        raw_idx = idx_arr.tobytes()
        buffer_views.append(
            {"buffer": 0, "byteOffset": cursor, "byteLength": len(raw_idx), "target": 34963}
        )
        accessors.append(
            {
                "bufferView": 1,
                "byteOffset": 0,
                "componentType": index_component_type,
                "count": int(idx_arr.size),
                "type": "SCALAR",
            }
        )
        bin_parts.append(raw_idx)
        cursor += len(raw_idx)
        prim["indices"] = 1

    bin_bytes = b"".join(bin_parts)
    bin_pad = (4 - (len(bin_bytes) % 4)) % 4
    if bin_pad:
        bin_bytes += b"\x00" * bin_pad

    mesh_node: dict[str, Any] = {"name": node_name, "mesh": 0}
    if node_spec:
        mesh_node.update(node_spec)

    if parent_spec is not None:
        root_node = {"name": "RootParent", "children": [1], **parent_spec}
        nodes = [root_node, mesh_node]
        scene_nodes = [0]
    else:
        nodes = [mesh_node]
        scene_nodes = [0]

    gltf = {
        "asset": {"version": "2.0", "generator": "pytest"},
        "scene": 0,
        "scenes": [{"name": "Scene", "nodes": scene_nodes}],
        "nodes": nodes,
        "meshes": [{"name": "Mesh0", "primitives": [prim]}],
        "accessors": accessors,
        "bufferViews": buffer_views,
        "buffers": [{"byteLength": len(bin_bytes)}],
    }

    json_bytes = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    json_pad = (4 - (len(json_bytes) % 4)) % 4
    if json_pad:
        json_bytes += b" " * json_pad

    total_len = 12 + 8 + len(json_bytes) + 8 + len(bin_bytes)
    data = b"".join(
        [
            struct.pack("<III", 0x46546C67, 2, total_len),
            struct.pack("<II", len(json_bytes), 0x4E4F534A),
            json_bytes,
            struct.pack("<II", len(bin_bytes), 0x004E4942),
            bin_bytes,
        ]
    )
    path.write_bytes(data)
    return path


def _write_box_obj(path: Path, x0: float, x1: float, y0: float, y1: float, z0: float, z1: float) -> Path:
    """Write a watertight Z-up box Wavefront .obj with outward CCW faces."""
    verts = [
        (x0, y0, z0),  # 1
        (x1, y0, z0),  # 2
        (x1, y1, z0),  # 3
        (x0, y1, z0),  # 4
        (x0, y0, z1),  # 5
        (x1, y0, z1),  # 6
        (x1, y1, z1),  # 7
        (x0, y1, z1),  # 8
    ]
    # Quads with outward normals in right-handed Z-up
    quads = [
        (1, 4, 3, 2),  # bottom (-Z)
        (5, 6, 7, 8),  # top (+Z)
        (1, 2, 6, 5),  # front (-Y)
        (2, 3, 7, 6),  # right (+X)
        (3, 4, 8, 7),  # back (+Y)
        (4, 1, 5, 8),  # left (-X)
    ]
    lines = ["# Unit test box"]
    for vx, vy, vz in verts:
        lines.append(f"v {vx} {vy} {vz}")
    for a, b, c, d in quads:
        lines.append(f"f {a} {b} {c} {d}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# 1. Schema & JSON Schema validation tests
# ---------------------------------------------------------------------------


def test_scene_asset_schema_defaults_validation_and_roundtrip(tmp_path: Path) -> None:
    asset = SceneAsset(id="SA1", name="Glass Curtain Wall", asset_path="assets/SA1_facade.glb")
    assert asset.source_format == "glb"
    assert asset.category == "facade"
    assert asset.offset_xyz == (0.0, 0.0, 0.0)
    assert asset.rotation_z_deg == 0.0
    assert asset.scale == 1.0
    assert asset.opacity == 1.0
    assert asset.visible is True
    assert asset.collision == "none"
    assert asset.triangle_count == 0
    assert asset.bounds_m is None

    # Bounds constraints & strict extra="forbid"
    with pytest.raises(ValidationError):
        SceneAsset(id="SA_BAD", name="Bad", asset_path="a.glb", scale=0.0)
    with pytest.raises(ValidationError):
        SceneAsset(id="SA_BAD", name="Bad", asset_path="a.glb", opacity=0.01)
    with pytest.raises(ValidationError):
        SceneAsset(id="SA_BAD", name="Bad", asset_path="a.glb", opacity=1.5)
    with pytest.raises(ValidationError):
        SceneAsset(id="SA_BAD", name="Bad", asset_path="a.glb", triangle_count=-1)
    with pytest.raises(ValidationError):
        SceneAsset(id="SA_BAD", name="Bad", asset_path="a.glb", unknown_field=1)  # type: ignore[call-arg]

    model = _sample_usm_model()
    assert model.scene_assets == []
    assert validate_usm(model) == []

    model.scene_assets.append(
        SceneAsset(
            id="SA1",
            name="North Facade",
            source_format="3dm",
            asset_path="assets/SA1_facade.glb",
            category="curtain_wall",
            offset_xyz=(1.0, -2.0, 0.5),
            rotation_z_deg=90.0,
            scale=1.0,
            opacity=0.65,
            visible=True,
            collision="solid",
            triangle_count=240,
            bounds_m=[0.0, 0.0, 0.0, 10.0, 5.0, 12.0],
        )
    )
    assert_valid_usm(model)

    usm_file = tmp_path / "model_with_scene.usm.json"
    save_usm(model, usm_file)
    reloaded = load_usm(usm_file)
    assert reloaded == model
    assert len(reloaded.scene_assets) == 1
    assert reloaded.scene_assets[0].bounds_m == [0.0, 0.0, 0.0, 10.0, 5.0, 12.0]


def test_usm_backward_compatibility_without_scene_assets_key(tmp_path: Path) -> None:
    model = _sample_usm_model()
    raw = json.loads(model.model_dump_json())
    raw.pop("scene_assets", None)

    legacy_file = tmp_path / "legacy_model.json"
    legacy_file.write_text(json.dumps(raw), encoding="utf-8")

    loaded = load_usm(legacy_file)
    assert loaded.scene_assets == []
    assert validate_usm(loaded) == []


# ---------------------------------------------------------------------------
# 2. Path resolution & GLB parser / inspector tests
# ---------------------------------------------------------------------------


def test_resolve_scene_asset_path(tmp_path: Path) -> None:
    abs_p = (tmp_path / "absolute.glb").resolve()
    assert resolve_scene_asset_path(abs_p, base_dir=tmp_path / "other") == abs_p

    rel_resolved = resolve_scene_asset_path("assets/SA1_box.glb", base_dir=tmp_path)
    assert rel_resolved == (tmp_path / "assets" / "SA1_box.glb").resolve()


def test_read_and_inspect_glb_indexed_and_node_transforms(tmp_path: Path) -> None:
    # Unit quad in Y-up XZ plane at y=0: x in [0, 2], z in [-3, -1] -> USM x=[0,2], y=[1,3], z=[0,0]
    pts = np.array(
        [
            [0.0, 0.0, -1.0],
            [2.0, 0.0, -1.0],
            [2.0, 0.0, -3.0],
            [0.0, 0.0, -3.0],
        ],
        dtype=np.float32,
    )
    tris = np.array([[0, 1, 2], [0, 2, 3]], dtype=np.uint16)

    # Test UNSIGNED_SHORT (5123) + parent translation + child scale
    glb_u16 = _write_custom_glb(
        tmp_path / "u16_transformed.glb",
        pts,
        tris,
        index_component_type=5123,
        parent_spec={"translation": [10.0, 4.0, 0.0]},
        node_spec={"scale": [2.0, 1.0, 2.0]},
        node_name="FloorPatch",
    )
    verts_yup, tri_idx = read_glb_triangles_yup(glb_u16)
    assert verts_yup.dtype == np.float32
    assert tri_idx.dtype == np.int32
    assert verts_yup.shape == (4, 3)
    assert tri_idx.shape == (2, 3)

    # Scaled x in [0,4] + 10 => [10,14]; y = 4; scaled z in [-6,-2] => USM y in [2, 6], z = 4
    meta = inspect_glb_metadata(glb_u16)
    assert meta["mesh_count"] == 1
    assert meta["triangle_count"] == 2
    assert meta["vertex_count"] == 4
    assert meta["node_names"] == ["RootParent", "FloorPatch"]
    assert meta["bounds_yup"]["min"] == pytest.approx([10.0, 4.0, -6.0])
    assert meta["bounds_yup"]["max"] == pytest.approx([14.0, 4.0, -2.0])
    assert meta["bounds_usm"] == pytest.approx([10.0, 2.0, 4.0, 14.0, 6.0, 4.0])

    # Test UNSIGNED_INT (5125) + 90 deg rotation around +Y quaternion [0, sin(45), 0, cos(45)]
    s45 = math.sin(math.pi / 4.0)
    c45 = math.cos(math.pi / 4.0)
    glb_u32 = _write_custom_glb(
        tmp_path / "u32_rotated.glb",
        np.array([[1.0, 0.0, 0.0], [2.0, 0.0, 0.0], [1.0, 1.0, 0.0]], dtype=np.float32),
        np.array([[0, 1, 2]], dtype=np.uint32),
        index_component_type=5125,
        node_spec={"rotation": [0.0, s45, 0.0, c45]},
    )
    v_rot, t_rot = read_glb_triangles_yup(glb_u32)
    assert t_rot.shape == (1, 3)
    # +X rotated +90 deg around +Y maps to -Z
    assert v_rot[0] == pytest.approx([0.0, 0.0, -1.0], abs=1e-5)
    assert v_rot[1] == pytest.approx([0.0, 0.0, -2.0], abs=1e-5)

    # Test invalid GLB header
    bad = tmp_path / "bad.glb"
    bad.write_bytes(b"NOT_A_GLB_FILE_1234567890")
    with pytest.raises(ValueError, match="Invalid GLB magic"):
        inspect_glb_metadata(bad)

    with pytest.raises(FileNotFoundError):
        read_glb_triangles_yup(tmp_path / "missing.glb")


# ---------------------------------------------------------------------------
# 3. Universal converter (.obj, .stl, .glb, .3dm) & USM importer tests
# ---------------------------------------------------------------------------


def test_convert_obj_stl_and_glb(tmp_path: Path) -> None:
    # 1) .obj (Z-up box: x=[0,4], y=[2,6], z=[0,3]) with translucent opacity
    obj_path = _write_box_obj(tmp_path / "curtain_wall.obj", 0.0, 4.0, 2.0, 6.0, 0.0, 3.0)
    obj_glb = tmp_path / "out" / "curtain_wall.glb"
    meta_obj = convert_scene_file_to_glb(
        obj_path, obj_glb, z_up=True, color_hex="#38bdf8", opacity=0.45
    )
    assert obj_glb.is_file()
    assert meta_obj["triangle_count"] == 12
    assert meta_obj["bounds_usm"] == pytest.approx([0.0, 2.0, 0.0, 4.0, 6.0, 3.0], abs=1e-3)
    assert meta_obj["bounds_yup"]["min"] == pytest.approx([0.0, 0.0, -6.0], abs=1e-3)
    assert meta_obj["bounds_yup"]["max"] == pytest.approx([4.0, 3.0, -2.0], abs=1e-3)

    # Verify BLEND alphaMode in GLB JSON chunk for translucent opacity
    raw = obj_glb.read_bytes()
    json_len = struct.unpack_from("<I", raw, 12)[0]
    gltf_json = json.loads(raw[20 : 20 + json_len].decode("utf-8"))
    mat = gltf_json["materials"][0]
    assert mat["alphaMode"] == "BLEND"
    assert mat["pbrMetallicRoughness"]["baseColorFactor"][3] == pytest.approx(0.45, abs=1e-3)

    # 2) .stl generated via PyVista
    stl_path = tmp_path / "canopy.stl"
    pv.Box(bounds=(1.0, 3.0, 4.0, 8.0, 2.0, 5.0)).triangulate().save(str(stl_path))
    stl_glb = tmp_path / "out" / "canopy.glb"
    meta_stl = convert_scene_file_to_glb(stl_path, stl_glb, z_up=True)
    assert stl_glb.is_file()
    assert meta_stl["triangle_count"] == 12
    assert meta_stl["bounds_usm"] == pytest.approx([1.0, 4.0, 2.0, 3.0, 8.0, 5.0], abs=1e-3)

    # 3) .glb pass-through copy
    copied_glb = tmp_path / "out" / "canopy_copy.glb"
    meta_glb = convert_scene_file_to_glb(stl_glb, copied_glb)
    assert copied_glb.is_file()
    assert meta_glb["triangle_count"] == 12
    assert meta_glb["bounds_usm"] == meta_stl["bounds_usm"]

    # 4) Unsupported extension
    txt_file = tmp_path / "notes.txt"
    txt_file.write_text("hello", encoding="utf-8")
    with pytest.raises(ValueError, match="Unsupported scene asset format"):
        convert_scene_file_to_glb(txt_file, tmp_path / "notes.glb")


def test_convert_3dm_invokes_structai_cad_and_handles_errors(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_3dm = tmp_path / "architectural_shell.3dm"
    fake_3dm.write_bytes(b"3D Geometry File Format")
    fake_exe = tmp_path / "structai-cad.exe"
    fake_exe.write_bytes(b"MZ")
    out_glb = tmp_path / "out" / "shell.glb"

    captured_cmd: list[str] = []

    def _fake_run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        assert kwargs.get("stdin") == subprocess.DEVNULL
        captured_cmd.extend(cmd)
        out_idx = cmd.index("--out") + 1
        json_idx = cmd.index("--json") + 1
        _write_custom_glb(
            Path(cmd[out_idx]),
            np.array([[0.0, 0.0, 0.0], [3.0, 0.0, 0.0], [0.0, 2.0, -4.0]], dtype=np.float32),
        )
        Path(cmd[json_idx]).write_text(
            json.dumps(
                {
                    "breps_with_render_mesh": 5,
                    "breps_missing_render_mesh": 1,
                    "warnings": ["1 Brep missing render mesh"],
                }
            ),
            encoding="utf-8",
        )
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", _fake_run)
    report = convert_scene_file_to_glb(fake_3dm, out_glb, cad_exe=fake_exe)

    assert captured_cmd[0] == str(fake_exe)
    assert captured_cmd[1] == "extract-3dm"
    assert "--in" in captured_cmd and "--out" in captured_cmd and "--json" in captured_cmd
    assert report["breps_with_render_mesh"] == 5
    assert report["breps_missing_render_mesh"] == 1
    assert report["warnings"] == ["1 Brep missing render mesh"]
    assert report["triangle_count"] == 1
    assert report["bounds_usm"] == pytest.approx([0.0, 0.0, 0.0, 3.0, 4.0, 2.0], abs=1e-3)

    # Non-zero exit code raises clear RuntimeError
    def _fail_run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(cmd, 2, stdout="", stderr="corrupt 3dm")

    monkeypatch.setattr(subprocess, "run", _fail_run)
    with pytest.raises(RuntimeError, match="corrupt 3dm"):
        convert_scene_file_to_glb(fake_3dm, out_glb, cad_exe=fake_exe)

    # Missing executable raises RuntimeError
    with pytest.raises(RuntimeError, match="not found"):
        convert_scene_file_to_glb(fake_3dm, out_glb, cad_exe=tmp_path / "no_such.exe")


def test_import_scene_asset_to_usm_ids_and_paths(tmp_path: Path) -> None:
    model = _sample_usm_model()
    project_dir = tmp_path / "project"
    assets_dir = project_dir / "scene_assets"
    obj1 = _write_box_obj(tmp_path / "Glass Facade (West).obj", 0.0, 2.0, 0.0, 1.0, 0.0, 4.0)
    obj2 = _write_box_obj(tmp_path / "Stair Flight.obj", 0.0, 3.0, 0.0, 2.0, 0.0, 3.0)

    a1, rep1 = import_scene_asset_to_usm(
        model,
        obj1,
        assets_dir=assets_dir,
        base_dir=project_dir,
        category="curtain_wall",
        collision="solid",
        opacity=0.6,
    )
    assert a1.id == "SA1"
    assert a1.source_format == "obj"
    assert a1.asset_path == "scene_assets/SA1_Glass_Facade_West.glb"
    assert a1.triangle_count == 12
    assert a1.bounds_m == pytest.approx([0.0, 0.0, 0.0, 2.0, 1.0, 4.0], abs=1e-3)
    assert rep1["triangle_count"] == 12
    assert resolve_scene_asset_path(a1.asset_path, base_dir=project_dir).is_file()

    # Import second asset outside base_dir -> stored as absolute path
    outside_assets = tmp_path / "external_assets"
    a2, _ = import_scene_asset_to_usm(
        model,
        obj2,
        assets_dir=outside_assets,
        base_dir=project_dir,
        name="Main Stair",
        category="stairs",
        collision="floor",
    )
    assert a2.id == "SA2"
    assert a2.name == "Main Stair"
    assert Path(a2.asset_path).is_absolute()
    assert len(model.scene_assets) == 2
    assert_valid_usm(model)


# ---------------------------------------------------------------------------
# 4. Walkthrough physics extraction & export_glb format alignment tests
# ---------------------------------------------------------------------------


def test_extract_walkthrough_physics_solid_floor_and_alignment(tmp_path: Path) -> None:
    # Build a Z-up box: x in [0, 2], y in [0, 1], z in [0, 3]
    # Top face has normal +Z (in Y-up: +Y = +1.0 >= 0.65), bottom has -Y, 4 sides have ny=0.
    obj_path = _write_box_obj(tmp_path / "podium.obj", 0.0, 2.0, 0.0, 1.0, 0.0, 3.0)
    glb_path = tmp_path / "podium.glb"
    convert_scene_file_to_glb(obj_path, glb_path, z_up=True)

    # 1) collision="none" and visible=False return empty
    none_asset = SceneAsset(id="SA0", name="Prop", asset_path=str(glb_path), collision="none")
    assert extract_scene_asset_walkthrough_physics(none_asset) == ([], [])

    hidden_asset = SceneAsset(
        id="SA_H", name="Hidden", asset_path=str(glb_path), collision="solid", visible=False
    )
    assert extract_scene_asset_walkthrough_physics(hidden_asset) == ([], [])

    # 2) collision="solid" with transform: scale=2, rot_z=90 deg CCW, offset_xyz=(10, 5, 1)
    # Original USM box [0,2] x [0,1] x [0,3]
    # Scale 2 -> [0,4] x [0,2] x [0,6]
    # Rotate +90 CCW around +Z: (x, y) -> (-y, x) => x in [-2, 0], y in [0, 4], z in [0, 6]
    # Offset (10, 5, 1) => USM x in [8, 10], y in [5, 9], z in [1, 7]
    # In glTF Y-up: x in [8, 10], y in [1, 7], z in [-9, -5]
    solid_asset = SceneAsset(
        id="SA1",
        name="Transformed Wall",
        asset_path=str(glb_path),
        collision="solid",
        scale=2.0,
        rotation_z_deg=90.0,
        offset_xyz=(10.0, 5.0, 1.0),
    )
    colliders, floors = extract_scene_asset_walkthrough_physics(solid_asset, max_colliders=1)
    assert floors == []
    assert len(colliders) == 1
    assert len(colliders[0]) == 6  # [x0, x1, y0, y1, z0, z1]
    assert colliders[0] == pytest.approx([8.0, 10.0, 1.0, 7.0, -9.0, -5.0], abs=1e-3)

    # 3) collision="floor" extracts ONLY the upward-facing top face (y_top = 3.0)
    floor_asset = SceneAsset(
        id="SA2",
        name="Walkable Deck",
        asset_path=str(glb_path),
        collision="floor",
        offset_xyz=(0.0, 0.0, 0.5),
    )
    f_colliders, slab_floors = extract_scene_asset_walkthrough_physics(floor_asset, max_floors=8)
    assert f_colliders == []
    assert len(slab_floors) == 1
    assert len(slab_floors[0]) == 5  # [x0, x1, z0, z1, y_top]
    # USM x=[0,2], y=[0,1], z_top=3.5 -> glTF Y-up x=[0,2], z=[-1,0], y_top=3.5
    assert slab_floors[0] == pytest.approx([0.0, 2.0, -1.0, 0.0, 3.5], abs=1e-3)

    # 4) Verify matrix-transformed node and cap behavior on multi-cell grid
    mat_col_major = [
        1.0, 0.0, 0.0, 0.0,
        0.0, 1.0, 0.0, 0.0,
        0.0, 0.0, 1.0, 0.0,
        5.0, 2.0, -3.0, 1.0,
    ]
    mat_glb = _write_custom_glb(
        tmp_path / "matrix_node.glb",
        np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 0.0, -1.0]], dtype=np.float32),
        node_spec={"matrix": mat_col_major},
    )
    m_verts, m_tris = read_glb_triangles_yup(mat_glb)
    assert m_tris.shape == (1, 3)
    assert m_verts[0] == pytest.approx([5.0, 2.0, -3.0], abs=1e-5)

    # 5) Verify 100% shape alignment with export_glb.build_walkthrough_payload
    model = _sample_usm_model()
    _, wt_meta = build_walkthrough_payload(model)
    assert len(wt_meta["colliders"]) >= 1
    assert len(wt_meta["colliders"][0]) == len(colliders[0]) == 6


def test_export_package_reexports_and_cad_finder() -> None:
    expected = {
        "resolve_scene_asset_path",
        "inspect_glb_metadata",
        "read_glb_triangles_and_colors_yup",
        "read_glb_triangles_yup",
        "find_structai_cad_exe",
        "convert_scene_file_to_glb",
        "import_scene_asset_to_usm",
        "extract_scene_asset_walkthrough_physics",
    }
    assert expected.issubset(set(export_pkg.__all__))
    for fn_name in expected:
        assert callable(getattr(export_pkg, fn_name))

    found = find_structai_cad_exe()
    assert found is None or isinstance(found, Path)


def test_read_glb_triangles_and_colors_yup_material_and_vertex_colors(tmp_path: Path) -> None:
    pts = np.array(
        [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]],
        dtype="<f4",
    )
    # Vertex colors (linear RGBA VEC4 floats): bright red, green, blue -> average ~ (1/3, 1/3, 1/3, 1)
    # Multiplied by baseColorFactor [1.0, 0.5, 0.5, 0.8] -> (0.333, 0.167, 0.167, 0.8)
    vcol_f32 = np.array(
        [
            [1.0, 0.0, 0.0, 1.0],
            [0.0, 1.0, 0.0, 1.0],
            [0.0, 0.0, 1.0, 1.0],
        ],
        dtype="<f4",
    )
    bin_raw = pos_bytes = pts.tobytes()
    vcol_offset = len(bin_raw)
    bin_raw += vcol_f32.tobytes()

    # Second mesh (non-COLOR_0) using pure material factor ~ sRGB(200, 100, 50, alpha=0.6)
    def _srgb_to_lin(ch: int) -> float:
        c = ch / 255.0
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    pos2_offset = len(bin_raw)
    bin_raw += pos_bytes

    gltf = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0, 1]}],
        "nodes": [{"mesh": 0}, {"mesh": 1}],
        "meshes": [
            {
                "primitives": [
                    {
                        "attributes": {"POSITION": 0, "COLOR_0": 1},
                        "material": 0,
                        "mode": 4,
                    }
                ]
            },
            {
                "primitives": [
                    {
                        "attributes": {"POSITION": 2},
                        "material": 1,
                        "mode": 4,
                    }
                ]
            },
        ],
        "materials": [
            {
                "pbrMetallicRoughness": {
                    "baseColorFactor": [1.0, 0.5, 0.5, 0.8],
                }
            },
            {
                "pbrMetallicRoughness": {
                    "baseColorFactor": [
                        _srgb_to_lin(200),
                        _srgb_to_lin(100),
                        _srgb_to_lin(50),
                        0.6,
                    ],
                }
            },
        ],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": len(pos_bytes)},
            {"buffer": 0, "byteOffset": vcol_offset, "byteLength": len(vcol_f32.tobytes())},
            {"buffer": 0, "byteOffset": pos2_offset, "byteLength": len(pos_bytes)},
        ],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3"},
            {"bufferView": 1, "componentType": 5126, "count": 3, "type": "VEC4"},
            {"bufferView": 2, "componentType": 5126, "count": 3, "type": "VEC3"},
        ],
        "buffers": [{"byteLength": len(bin_raw)}],
    }
    json_bytes = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    json_bytes += b" " * ((4 - (len(json_bytes) % 4)) % 4)
    bin_raw += b"\x00" * ((4 - (len(bin_raw) % 4)) % 4)
    glb_path = tmp_path / "colored.glb"
    total_len = 12 + 8 + len(json_bytes) + 8 + len(bin_raw)
    glb_path.write_bytes(
        b"".join(
            [
                struct.pack("<III", 0x46546C67, 2, total_len),
                struct.pack("<II", len(json_bytes), 0x4E4F534A),
                json_bytes,
                struct.pack("<II", len(bin_raw), 0x004E4942),
                bin_raw,
            ]
        )
    )

    verts, tris, face_rgba = read_glb_triangles_and_colors_yup(glb_path)
    assert verts.shape == (6, 3)
    assert tris.shape == (2, 3)
    assert face_rgba.shape == (2, 4)
    assert face_rgba.dtype == np.uint8

    # Tri 0: linear [1/3, 1/6, 1/6, 0.8] -> sRGB ~ [156, 114, 114, 204]
    assert 150 <= int(face_rgba[0, 0]) <= 162
    assert 108 <= int(face_rgba[0, 1]) <= 120
    assert 198 <= int(face_rgba[0, 3]) <= 208

    # Tri 1: exact sRGB(200, 100, 50, 0.6*255=153)
    assert abs(int(face_rgba[1, 0]) - 200) <= 1
    assert abs(int(face_rgba[1, 1]) - 100) <= 1
    assert abs(int(face_rgba[1, 2]) - 50) <= 1
    assert abs(int(face_rgba[1, 3]) - 153) <= 1
