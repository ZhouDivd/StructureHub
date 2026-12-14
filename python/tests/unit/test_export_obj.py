"""Unit tests for the zero-external-dependency Wavefront OBJ/MTL exporter."""

from __future__ import annotations

import math
import time
from pathlib import Path

import numpy as np

from structai.export.export_obj import OBJ_MATERIALS, export_usm_to_obj
from structai.usm import (
    Area,
    Material,
    Member,
    Meta,
    Node,
    Section,
    UsmModel,
    compute_csi_axes,
    gb_concrete,
    gb_steel,
    parse_section,
)


def _parse_obj(obj_path: Path) -> dict[str, object]:
    """Parse key structural directives from a Wavefront ``.obj`` file."""
    mtllibs: list[str] = []
    vertices: list[tuple[float, float, float]] = []
    normals: list[tuple[float, float, float]] = []
    objects: list[str] = []
    usemtls: list[str] = []
    faces: list[list[tuple[int, int]]] = []

    for raw in obj_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        cmd = parts[0]
        if cmd == "mtllib":
            mtllibs.append(line[len("mtllib ") :].strip())
        elif cmd == "v":
            assert len(parts) == 4
            vertices.append((float(parts[1]), float(parts[2]), float(parts[3])))
        elif cmd == "vn":
            assert len(parts) == 4
            normals.append((float(parts[1]), float(parts[2]), float(parts[3])))
        elif cmd == "o":
            assert len(parts) == 2, f"OBJ object name must have no spaces: {line!r}"
            objects.append(parts[1])
        elif cmd == "usemtl":
            assert len(parts) == 2
            usemtls.append(parts[1])
        elif cmd == "f":
            tokens = parts[1:]
            tri: list[tuple[int, int]] = []
            for tok in tokens:
                assert "//" in tok, f"Expected v//vn face token, got {tok!r}"
                v_str, n_str = tok.split("//", maxsplit=1)
                tri.append((int(v_str), int(n_str)))
            faces.append(tri)

    return {
        "mtllibs": mtllibs,
        "vertices": vertices,
        "normals": normals,
        "objects": objects,
        "usemtls": usemtls,
        "faces": faces,
    }


def _parse_mtl_names(mtl_path: Path) -> set[str]:
    """Return all ``newmtl`` names defined in a Wavefront ``.mtl`` file."""
    names: set[str] = set()
    for raw in mtl_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line.startswith("newmtl "):
            names.add(line.split(maxsplit=1)[1].strip())
    return names


def _make_full_building_model() -> UsmModel:
    """Create a 2-story mixed frame with I-beams, pipe braces, RC columns, slabs, walls, and timber."""
    mat_c = gb_concrete("C30")
    mat_s = gb_steel("Q355")
    mat_other = Material(
        id="TIMBER_GL24",
        type="other",
        grade="GL24",
        e=1.1e7,
        nu=0.3,
        density=5.0,
    )

    sec_col = parse_section("500x500", mat_c.id).model_copy(update={"id": "COL_500x500"})
    sec_beam = parse_section("H400x200x8x12", mat_s.id).model_copy(update={"id": "BEAM_H400"})
    sec_pipe = Section(
        id="PIPE_219x8",
        shape="pipe",
        dims={"od": 0.219, "tw": 0.008},
        material_id=mat_s.id,
    )
    sec_other = Section(
        id="OTHER_200x300",
        shape="rect",
        dims={"h": 0.30, "b": 0.20},
        material_id=mat_other.id,
    )

    coords = {
        "N1": (0.0, 0.0, 0.0),
        "N2": (6.0, 0.0, 0.0),
        "N3": (0.0, 5.0, 0.0),
        "N4": (6.0, 5.0, 0.0),
        "N5": (0.0, 0.0, 3.6),
        "N6": (6.0, 0.0, 3.6),
        "N7": (0.0, 5.0, 3.6),
        "N8": (6.0, 5.0, 3.6),
        "N9": (0.0, 0.0, 7.2),
        "N10": (6.0, 0.0, 7.2),
        "N11": (0.0, 5.0, 7.2),
        "N12": (6.0, 5.0, 7.2),
    }
    nodes = [
        Node(
            id=nid,
            xyz=xyz,
            restraint=(True,) * 6 if xyz[2] == 0.0 else (False,) * 6,
        )
        for nid, xyz in coords.items()
    ]

    def _mem(mid: str, i_id: str, j_id: str, sec_id: str, role: str) -> Member:
        return Member(
            id=mid,
            i_node=i_id,
            j_node=j_id,
            section_id=sec_id,
            role=role,  # type: ignore[arg-type]
            local_axes=compute_csi_axes(coords[i_id], coords[j_id]),
        )

    members = [
        # Story1 concrete columns
        _mem("C1_1", "N1", "N5", sec_col.id, "column"),
        _mem("C1_2", "N2", "N6", sec_col.id, "column"),
        _mem("C1_3", "N3", "N7", sec_col.id, "column"),
        _mem("C1_4", "N4", "N8", sec_col.id, "column"),
        # Story1 steel I-section beams
        _mem("B1_1", "N5", "N6", sec_beam.id, "beam"),
        _mem("B1_2", "N7", "N8", sec_beam.id, "beam"),
        _mem("B1_3", "N5", "N7", sec_beam.id, "beam"),
        _mem("B1_4", "N6", "N8", sec_beam.id, "beam"),
        # Story1 steel pipe brace
        _mem("BR1_1", "N1", "N6", sec_pipe.id, "brace"),
        # Story2 concrete columns + steel beams + other-material frame member
        _mem("C2_1", "N5", "N9", sec_col.id, "column"),
        _mem("C2_2", "N6", "N10", sec_col.id, "column"),
        _mem("B2_1", "N9", "N10", sec_beam.id, "beam"),
        _mem("O2_1", "N11", "N12", sec_other.id, "other"),
    ]

    areas = [
        Area(
            id="SLAB_1",
            node_ids=["N5", "N6", "N8", "N7"],
            type="slab",
            thickness=0.15,
            material_id=mat_c.id,
        ),
        Area(
            id="WALL_1",
            node_ids=["N3", "N4", "N8", "N7"],
            type="wall",
            thickness=0.25,
            material_id=mat_c.id,
        ),
    ]

    return UsmModel(
        meta=Meta(project="OBJ_Test_Building"),
        materials=[mat_c, mat_s, mat_other],
        sections=[sec_col, sec_beam, sec_pipe, sec_other],
        nodes=nodes,
        members=members,
        areas=areas,
    )


def test_export_obj_creates_valid_obj_and_mtl(tmp_path: Path) -> None:
    model = _make_full_building_model()
    out_obj = tmp_path / "frame_model.obj"

    summary = export_usm_to_obj(model, out_obj, detail_level="fine")

    obj_path = Path(summary["obj_path"])
    mtl_path = Path(summary["mtl_path"])
    assert obj_path == out_obj
    assert mtl_path == out_obj.with_suffix(".mtl")
    assert obj_path.is_file()
    assert mtl_path.is_file()

    parsed = _parse_obj(obj_path)
    mtl_names = _parse_mtl_names(mtl_path)

    # All 5 architectural materials exist in .mtl
    assert set(OBJ_MATERIALS.keys()).issubset(mtl_names)
    assert parsed["mtllibs"] == [mtl_path.name]

    # Every usemtl exists as newmtl in .mtl
    usemtls = parsed["usemtls"]
    assert isinstance(usemtls, list) and len(usemtls) > 0
    for mat_name in usemtls:
        assert mat_name in mtl_names
    assert set(summary["materials"]) == {
        "Concrete_Frame",
        "Steel_Frame",
        "Other_Frame",
        "Concrete_Slab",
        "Concrete_Wall",
    }

    vertices = parsed["vertices"]
    normals = parsed["normals"]
    faces = parsed["faces"]
    objects = parsed["objects"]
    assert isinstance(vertices, list)
    assert isinstance(normals, list)
    assert isinstance(faces, list)
    assert isinstance(objects, list)

    assert summary["vertex_count"] == len(vertices)
    assert summary["triangle_count"] == len(faces)
    assert summary["group_count"] == len(objects)
    assert summary["vertex_count"] > 0
    assert summary["triangle_count"] > 0

    # All faces must be triangles with valid 1-based vertex and normal indices
    v_count = len(vertices)
    n_count = len(normals)
    for tri in faces:
        assert len(tri) == 3
        for v_idx, n_idx in tri:
            assert 1 <= v_idx <= v_count
            assert 1 <= n_idx <= n_count

    # All normals must be finite unit vectors
    for nx, ny, nz in normals:
        norm_len = math.sqrt(nx * nx + ny * ny + nz * nz)
        assert math.isfinite(norm_len)
        assert abs(norm_len - 1.0) < 1e-4

    # Check story-grouped object naming
    assert "Story1_Columns" in objects
    assert "Story1_Beams" in objects
    assert "Story1_Braces" in objects
    assert "Story1_Slabs" in objects
    assert "Story1_Walls" in objects
    assert "Story2_Columns" in objects
    assert "Story2_Beams" in objects


def test_export_obj_y_up_coordinate_transform(tmp_path: Path) -> None:
    model = _make_full_building_model()
    z_up_obj = tmp_path / "z_up.obj"
    y_up_obj = tmp_path / "y_up.obj"

    res_z = export_usm_to_obj(model, z_up_obj, y_up=False, detail_level="fine")
    res_y = export_usm_to_obj(model, y_up_obj, y_up=True, detail_level="fine")

    assert res_z["vertex_count"] == res_y["vertex_count"]
    assert res_z["triangle_count"] == res_y["triangle_count"]

    pz = _parse_obj(z_up_obj)
    py = _parse_obj(y_up_obj)

    vz = np.asarray(pz["vertices"], dtype=np.float64)
    vy = np.asarray(py["vertices"], dtype=np.float64)
    expected_y = np.column_stack((vz[:, 0], vz[:, 2], -vz[:, 1]))
    np.testing.assert_allclose(vy, expected_y, atol=1e-5)

    # Verify triangle face normals also obey (nx, ny, nz) -> (nx, nz, -ny)
    nz_arr = np.asarray(pz["normals"], dtype=np.float64)
    ny_arr = np.asarray(py["normals"], dtype=np.float64)
    fz = pz["faces"]
    fy = py["faces"]
    assert isinstance(fz, list) and isinstance(fy, list)
    assert len(fz) == len(fy)

    for tri_z, tri_y in zip(fz[:60], fy[:60]):
        n_z = nz_arr[tri_z[0][1] - 1]
        n_y = ny_arr[tri_y[0][1] - 1]
        expected_ny = np.array([n_z[0], n_z[2], -n_z[1]])
        np.testing.assert_allclose(n_y, expected_ny, atol=1e-4)


def test_export_obj_detail_level_and_area_flags(tmp_path: Path) -> None:
    model = _make_full_building_model()
    res_fine = export_usm_to_obj(model, tmp_path / "fine.obj", detail_level="fine")
    res_coarse = export_usm_to_obj(model, tmp_path / "coarse.obj", detail_level="coarse")
    # 5 I-section beams: 18 quads (36 tris) in fine vs 6 quads (12 tris) in coarse -> 120 tris delta
    assert res_fine["triangle_count"] - res_coarse["triangle_count"] == 5 * 24

    res_no_slabs = export_usm_to_obj(model, tmp_path / "no_slabs.obj", include_slabs=False)
    assert "Concrete_Slab" not in res_no_slabs["materials"]
    assert "Concrete_Wall" in res_no_slabs["materials"]

    res_no_walls = export_usm_to_obj(model, tmp_path / "no_walls.obj", include_walls=False)
    assert "Concrete_Wall" not in res_no_walls["materials"]
    assert "Concrete_Slab" in res_no_walls["materials"]


def test_export_obj_concave_l_shaped_slab_triangulation(tmp_path: Path) -> None:
    """Concave L-shaped slab should triangulate cleanly with exact area and no inverted faces."""
    mat_c = gb_concrete("C30")
    # L-shape: 6x6 square minus 3x3 corner -> exact area = 36 - 9 = 27.0 m^2
    poly = [
        ("P1", (0.0, 0.0, 3.0)),
        ("P2", (6.0, 0.0, 3.0)),
        ("P3", (6.0, 3.0, 3.0)),
        ("P4", (3.0, 3.0, 3.0)),
        ("P5", (3.0, 6.0, 3.0)),
        ("P6", (0.0, 6.0, 3.0)),
    ]
    model = UsmModel(
        meta=Meta(project="Concave_Slab"),
        materials=[mat_c],
        nodes=[Node(id=nid, xyz=xyz) for nid, xyz in poly],
        areas=[
            Area(
                id="L_SLAB",
                node_ids=[nid for nid, _ in poly],
                type="slab",
                thickness=0.20,
                material_id=mat_c.id,
            )
        ],
    )

    out_obj = tmp_path / "concave_slab.obj"
    summary = export_usm_to_obj(model, out_obj)

    # Top (6-2=4 tris) + Bottom (6-2=4 tris) + 6 sides (6*2=12 tris) = 20 tris
    assert summary["triangle_count"] == 20

    parsed = _parse_obj(out_obj)
    verts = np.asarray(parsed["vertices"], dtype=np.float64)
    faces = parsed["faces"]
    assert isinstance(faces, list)

    # Sum signed +Z area of top-face triangles (all 3 vertices at z == 3.0)
    top_area = 0.0
    top_count = 0
    for tri in faces:
        p0 = verts[tri[0][0] - 1]
        p1 = verts[tri[1][0] - 1]
        p2 = verts[tri[2][0] - 1]
        if abs(p0[2] - 3.0) < 1e-4 and abs(p1[2] - 3.0) < 1e-4 and abs(p2[2] - 3.0) < 1e-4:
            cross_z = float(np.cross(p1 - p0, p2 - p0)[2])
            assert cross_z > 0.0, "Concave ear-clipping emitted inverted or degenerate triangle"
            top_area += 0.5 * cross_z
            top_count += 1

    assert top_count == 4
    assert abs(top_area - 27.0) < 1e-4


def test_export_obj_space_structure_and_empty_model(tmp_path: Path) -> None:
    mat_s = gb_steel("Q355")
    sec_pipe = Section(id="P114", shape="pipe", dims={"od": 0.114, "tw": 0.005}, material_id=mat_s.id)
    truss = UsmModel(
        meta=Meta(project="Space_Truss"),
        materials=[mat_s],
        sections=[sec_pipe],
        nodes=[
            Node(id="N1", xyz=(0.0, 0.0, 0.0)),
            Node(id="N2", xyz=(4.0, 0.0, 0.0)),
            Node(id="N3", xyz=(2.0, 0.0, 2.0)),
        ],
        members=[
            Member(
                id="TC_1",
                i_node="N1",
                j_node="N3",
                section_id=sec_pipe.id,
                role="truss",
                local_axes=compute_csi_axes((0.0, 0.0, 0.0), (2.0, 0.0, 2.0)),
                group="Top Chord",
            ),
            Member(
                id="BC_1",
                i_node="N1",
                j_node="N2",
                section_id=sec_pipe.id,
                role="truss",
                local_axes=compute_csi_axes((0.0, 0.0, 0.0), (4.0, 0.0, 0.0)),
            ),
        ],
    )
    out_truss = tmp_path / "truss.obj"
    res = export_usm_to_obj(truss, out_truss)
    parsed = _parse_obj(out_truss)
    assert res["group_count"] == 2
    assert set(parsed["objects"]) == {"Structure_Top_Chord", "Structure_Trusses"}  # type: ignore[arg-type]

    # Empty model should still write valid .obj and .mtl
    empty = UsmModel(meta=Meta(project="Empty"))
    out_empty = tmp_path / "empty.obj"
    res_empty = export_usm_to_obj(empty, out_empty)
    assert res_empty["vertex_count"] == 0
    assert res_empty["triangle_count"] == 0
    assert res_empty["group_count"] == 0
    assert res_empty["materials"] == []
    assert out_empty.is_file()
    assert out_empty.with_suffix(".mtl").is_file()


def test_export_obj_performance_5000_members(tmp_path: Path) -> None:
    """Exporting a 5,000+ member extruded model must complete in under 2 seconds."""
    mat_c = gb_concrete("C30")
    mat_s = gb_steel("Q355")
    sec_col = parse_section("500x500", mat_c.id).model_copy(update={"id": "COL"})
    sec_beam = parse_section("H400x200x8x12", mat_s.id).model_copy(update={"id": "BM"})

    # 11 x 11 grid x 15 stories -> 1815 columns + 3300 beams = 5115 members
    nx, ny, nz = 11, 11, 15
    nodes: list[Node] = []
    coords: dict[str, tuple[float, float, float]] = {}
    for k in range(nz + 1):
        z = k * 3.6
        for j in range(ny):
            y = j * 6.0
            for i in range(nx):
                x = i * 6.0
                nid = f"N_{i}_{j}_{k}"
                coords[nid] = (x, y, z)
                nodes.append(Node(id=nid, xyz=(x, y, z)))

    col_axes = compute_csi_axes((0.0, 0.0, 0.0), (0.0, 0.0, 3.6))
    bx_axes = compute_csi_axes((0.0, 0.0, 3.6), (6.0, 0.0, 3.6))
    by_axes = compute_csi_axes((0.0, 0.0, 3.6), (0.0, 6.0, 3.6))

    members: list[Member] = []
    for k in range(nz):
        for j in range(ny):
            for i in range(nx):
                members.append(
                    Member(
                        id=f"C_{i}_{j}_{k}",
                        i_node=f"N_{i}_{j}_{k}",
                        j_node=f"N_{i}_{j}_{k + 1}",
                        section_id=sec_col.id,
                        role="column",
                        local_axes=col_axes,
                    )
                )
        for j in range(ny):
            for i in range(nx - 1):
                members.append(
                    Member(
                        id=f"BX_{i}_{j}_{k + 1}",
                        i_node=f"N_{i}_{j}_{k + 1}",
                        j_node=f"N_{i + 1}_{j}_{k + 1}",
                        section_id=sec_beam.id,
                        role="beam",
                        local_axes=bx_axes,
                    )
                )
        for j in range(ny - 1):
            for i in range(nx):
                members.append(
                    Member(
                        id=f"BY_{i}_{j}_{k + 1}",
                        i_node=f"N_{i}_{j}_{k + 1}",
                        j_node=f"N_{i}_{j + 1}_{k + 1}",
                        section_id=sec_beam.id,
                        role="beam",
                        local_axes=by_axes,
                    )
                )

    assert len(members) > 5000

    model = UsmModel(
        meta=Meta(project="Perf_5K_Frame"),
        materials=[mat_c, mat_s],
        sections=[sec_col, sec_beam],
        nodes=nodes,
        members=members,
    )

    out_obj = tmp_path / "perf_5k.obj"
    t0 = time.perf_counter()
    summary = export_usm_to_obj(model, out_obj, detail_level="auto")
    elapsed = time.perf_counter() - t0

    assert summary["vertex_count"] > 90_000
    assert summary["triangle_count"] > 140_000
    assert elapsed < 2.0, f"5,115-member OBJ export took {elapsed:.3f}s (budget < 2.0s)"
