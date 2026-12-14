"""Unit tests for the pure-Python ISO 10303-21 IFC4 STEP exporter."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from structai.export.export_ifc import _ifc_str, _new_ifc_guid, export_usm_to_ifc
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
    StoryDriftResult,
    UsmModel,
    UsmResults,
    compute_csi_axes,
)

_ENTITY_DEF_RE = re.compile(r"^#(\d+)=([A-Z0-9_]+)\((.*)\);$")
_REF_TOKEN_RE = re.compile(r"#(\d+)")
_IFC_GUID_ALPHABET = set("0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz_$")


def _strip_step_strings(line: str) -> str:
    """Remove single-quoted STEP string literals so `#123` inside text is ignored."""
    return re.sub(r"'(?:''|[^'])*'", "''", line)


def _parse_data_section(step_text: str) -> dict[int, tuple[str, str]]:
    """Parse DATA; ... ENDSEC; into `{entity_id: (entity_type, raw_args)}` and verify integrity."""
    lines = [ln.strip() for ln in step_text.splitlines() if ln.strip()]
    data_idx = lines.index("DATA;")
    end_idx = lines.index("ENDSEC;", data_idx)
    data_lines = lines[data_idx + 1 : end_idx]

    entities: dict[int, tuple[str, str]] = {}
    for ln in data_lines:
        m = _ENTITY_DEF_RE.match(ln)
        assert m is not None, f"Malformed STEP DATA line: {ln}"
        eid = int(m.group(1))
        assert eid not in entities, f"Duplicate entity ID #{eid}"
        entities[eid] = (m.group(2), m.group(3))

    # Full referential integrity check: every #id referenced must be defined in DATA;
    defined_ids = set(entities.keys())
    for eid, (etype, raw_args) in entities.items():
        cleaned = _strip_step_strings(raw_args)
        for ref_str in _REF_TOKEN_RE.findall(cleaned):
            ref_id = int(ref_str)
            assert ref_id in defined_ids, (
                f"Dangling reference #{ref_id} in #{eid}={etype}({raw_args})"
            )

    return entities


def _build_mixed_model() -> UsmModel:
    nodes = [
        # Ground level (z=0.0)
        Node(id="N1", xyz=(0.0, 0.0, 0.0), restraint=(True, True, True, True, True, True)),
        Node(id="N2", xyz=(6.0, 0.0, 0.0), restraint=(True, True, True, True, True, True)),
        Node(id="N3", xyz=(6.0, 6.0, 0.0), restraint=(True, True, True, True, True, True)),
        Node(id="N4", xyz=(0.0, 6.0, 0.0), restraint=(True, True, True, True, True, True)),
        # Story 1 (z=3.6)
        Node(id="N5", xyz=(0.0, 0.0, 3.6)),
        Node(id="N6", xyz=(6.0, 0.0, 3.6)),
        Node(id="N7", xyz=(6.0, 6.0, 3.6)),
        Node(id="N8", xyz=(0.0, 6.0, 3.6)),
    ]
    nmap = {n.id: n.xyz for n in nodes}

    materials = [
        Material(
            id="Q355",
            type="steel",
            grade="Q355B",
            e=2.06e8,
            nu=0.3,
            density=78.5,
            fy=355.0e3,
        ),
        Material(
            id="C40",
            type="concrete",
            grade="C40",
            e=3.25e7,
            nu=0.2,
            density=25.0,
            fc=19.1e3,
        ),
    ]

    sections = [
        Section(
            id="HN400x200x8x13",
            shape="i_section",
            dims={"h": 0.4, "bf": 0.2, "tw": 0.008, "tf": 0.013},
            material_id="Q355",
        ),
        Section(
            id="BOX400x400x16",
            shape="box",
            dims={"h": 0.4, "b": 0.4, "tw": 0.016, "tf": 0.016},
            material_id="Q355",
        ),
        Section(
            id="PIPE219x10",
            shape="pipe",
            dims={"od": 0.219, "tw": 0.010},
            material_id="Q355",
        ),
        Section(
            id="ROD40",
            shape="pipe",
            dims={"od": 0.040, "tw": 0.020},
            material_id="Q355",
        ),
        Section(
            id="C500x500",
            shape="rect",
            dims={"b": 0.5, "h": 0.5},
            material_id="C40",
        ),
        Section(
            id="B300x600",
            shape="rect",
            dims={"b": 0.3, "h": 0.6},
            material_id="C40",
        ),
    ]

    members = [
        Member(
            id="COL_STEEL",
            i_node="N1",
            j_node="N5",
            section_id="BOX400x400x16",
            role="column",
            local_axes=compute_csi_axes(nmap["N1"], nmap["N5"]),
        ),
        Member(
            id="COL_RC",
            i_node="N2",
            j_node="N6",
            section_id="C500x500",
            role="column",
            local_axes=compute_csi_axes(nmap["N2"], nmap["N6"]),
        ),
        Member(
            id="BM_STEEL",
            i_node="N5",
            j_node="N6",
            section_id="HN400x200x8x13",
            role="beam",
            local_axes=compute_csi_axes(nmap["N5"], nmap["N6"]),
            cardinal_point=8,  # top-center -> -0.5 * h along e2 (+Z)
            offset_local=(0.0, 0.0, 0.05),  # +0.05 along e3
        ),
        Member(
            id="BM_RC",
            i_node="N6",
            j_node="N7",
            section_id="B300x600",
            role="beam",
            local_axes=compute_csi_axes(nmap["N6"], nmap["N7"]),
        ),
        Member(
            id="BR_PIPE",
            i_node="N1",
            j_node="N6",
            section_id="PIPE219x10",
            role="brace",
            local_axes=compute_csi_axes(nmap["N1"], nmap["N6"]),
        ),
        Member(
            id="TR_ROD",
            i_node="N2",
            j_node="N5",
            section_id="ROD40",
            role="truss",
            local_axes=compute_csi_axes(nmap["N2"], nmap["N5"]),
        ),
    ]

    areas = [
        Area(
            id="SLAB_1",
            node_ids=["N5", "N6", "N7", "N8"],
            type="slab",
            thickness=0.15,
            material_id="C40",
            section_id="SLAB150",
        ),
        Area(
            id="WALL_1",
            node_ids=["N4", "N3", "N7", "N8"],
            type="wall",
            thickness=0.25,
            material_id="C40",
            section_id="WALL250",
        ),
    ]

    results = UsmResults(
        story_drifts={
            "WIND_X": [
                StoryDriftResult(story="一层", direction="X", drift=0.0012, z=3.6),
            ]
        },
        member_forces={
            "ULS": {
                "COL_STEEL": MemberForceResult(
                    stations=[0.0, 3.6],
                    p=[-450.0, -420.0],
                    v2=[20.0, 20.0],
                    v3=[0.0, 0.0],
                    t=[0.0, 0.0],
                    m2=[0.0, 0.0],
                    m3=[45.0, -35.0],
                ),
                "COL_RC": MemberForceResult(
                    stations=[0.0, 3.6],
                    p=[-900.0, -850.0],
                    v2=[15.0, 15.0],
                    v3=[0.0, 0.0],
                    t=[0.0, 0.0],
                    m2=[10.0, -10.0],
                    m3=[60.0, -50.0],
                ),
                "BM_STEEL": MemberForceResult(
                    stations=[0.0, 3.0, 6.0],
                    p=[-10.0, -10.0, -10.0],
                    v2=[50.0, 0.0, -50.0],
                    v3=[0.0, 0.0, 0.0],
                    t=[0.0, 0.0, 0.0],
                    m2=[0.0, 0.0, 0.0],
                    m3=[-80.0, 120.0, -80.0],
                ),
                "BM_RC": MemberForceResult(
                    stations=[0.0, 3.0, 6.0],
                    p=[0.0, 0.0, 0.0],
                    v2=[40.0, 0.0, -40.0],
                    v3=[0.0, 0.0, 0.0],
                    t=[0.0, 0.0, 0.0],
                    m2=[0.0, 0.0, 0.0],
                    m3=[-95.0, 110.0, -95.0],
                ),
                "BR_PIPE": MemberForceResult(
                    stations=[0.0, 7.0],
                    p=[-180.0, -180.0],
                    v2=[0.0, 0.0],
                    v3=[0.0, 0.0],
                    t=[0.0, 0.0],
                    m2=[0.0, 0.0],
                    m3=[0.0, 0.0],
                ),
                "TR_ROD": MemberForceResult(
                    stations=[0.0, 7.0],
                    p=[65.0, 65.0],
                    v2=[0.0, 0.0],
                    v3=[0.0, 0.0],
                    t=[0.0, 0.0],
                    m2=[0.0, 0.0],
                    m3=[0.0, 0.0],
                ),
            }
        },
        steel_design={
            "BM_STEEL": SteelDesignResult(
                design_section="HN400x200x8x13",
                status="OK",
                pmm_combo="ULS",
                pmm_ratio=0.725,
            )
        },
        concrete_design={
            "COL_RC": ConcreteDesignResult(
                role="column",
                governing_combo="ULS",
                as_col_cm2=28.4,
                pmm_ratio=0.61,
            )
        },
    )

    return UsmModel(
        meta=Meta(project="测试办公楼-A栋", source="unit-test"),
        materials=materials,
        sections=sections,
        nodes=nodes,
        members=members,
        areas=areas,
        results=results,
    )


def test_ifc_helpers_guid_and_step_string_encoding() -> None:
    guids = {_new_ifc_guid() for _ in range(50)}
    assert len(guids) == 50
    for g in guids:
        assert len(g) == 22
        assert set(g).issubset(_IFC_GUID_ALPHABET)
        assert g[0] in "0123"

    # ASCII escaping
    assert _ifc_str("Beam 'A'\\1") == "'Beam ''A''\\\\1'"
    # Chinese STEP \X2\...\X0\ hex escaping
    encoded = _ifc_str("办公楼A-1层")
    assert encoded.isascii()
    assert "\\X2\\529E516C697C\\X0\\" in encoded
    assert "\\X2\\5C42\\X0\\" in encoded
    assert encoded == "'\\X2\\529E516C697C\\X0\\A-1\\X2\\5C42\\X0\\'"


def test_export_mixed_model_ifc4_structure_and_integrity(tmp_path: Path) -> None:
    model = _build_mixed_model()
    out_file = tmp_path / "测试模型_export.ifc"

    summary = export_usm_to_ifc(model, out_file)

    assert out_file.exists()
    raw_bytes = out_file.read_bytes()
    assert all(b < 128 for b in raw_bytes), "IFC STEP file must be pure ASCII"

    text = raw_bytes.decode("ascii")
    assert text.startswith("ISO-10303-21;\nHEADER;\n")
    assert "FILE_DESCRIPTION(('ViewDefinition [ReferenceView_V1.2]'),'2;1');" in text
    assert "FILE_SCHEMA(('IFC4'));" in text
    assert text.rstrip().endswith("END-ISO-10303-21;")

    # Verify Chinese project & story names encoded with \X2\...\X0\
    assert "\\X2\\6D4B8BD5529E516C697C\\X0\\" in text  # 测试办公楼
    assert "\\X2\\4E005C42\\X0\\" in text  # 一层

    entities = _parse_data_section(text)
    types_present = {etype for etype, _ in entities.values()}

    # Required parametric profiles
    assert "IFCISHAPEPROFILEDEF" in types_present
    assert "IFCRECTANGLEHOLLOWPROFILEDEF" in types_present
    assert "IFCCIRCLEHOLLOWPROFILEDEF" in types_present
    assert "IFCCIRCLEPROFILEDEF" in types_present
    assert "IFCRECTANGLEPROFILEDEF" in types_present
    assert "IFCARBITRARYCLOSEDPROFILEDEF" in types_present

    # Required structural BIM elements & spatial hierarchy
    for required_type in (
        "IFCPROJECT",
        "IFCSITE",
        "IFCBUILDING",
        "IFCBUILDINGSTOREY",
        "IFCRELAGGREGATES",
        "IFCRELCONTAINEDINSPATIALSTRUCTURE",
        "IFCCOLUMN",
        "IFCBEAM",
        "IFCMEMBER",
        "IFCSLAB",
        "IFCWALL",
        "IFCMATERIAL",
        "IFCRELASSOCIATESMATERIAL",
        "IFCPROPERTYSET",
        "IFCRELDEFINESBYPROPERTIES",
    ):
        assert required_type in types_present, f"Missing {required_type}"

    # Verify summary counts
    assert summary["path"] == str(out_file)
    assert summary["file_size_bytes"] == len(raw_bytes)
    assert summary["storey_count"] == 1
    assert summary["column_count"] == 2
    assert summary["beam_count"] == 2
    assert summary["member_count"] == 2
    assert summary["slab_count"] == 1
    assert summary["wall_count"] == 1
    assert summary["entity_count"] == len(entities)

    # Materials must be grouped by material_id (Q355 and C40 -> exactly 2 relations)
    mat_rels = [args for etype, args in entities.values() if etype == "IFCRELASSOCIATESMATERIAL"]
    assert len(mat_rels) == 2

    # Pset_StructAI attached to all 8 elements (6 members + 2 areas)
    psets = [
        args
        for etype, args in entities.values()
        if etype == "IFCPROPERTYSET" and "'Pset_StructAI'" in args
    ]
    assert len(psets) == 8

    # Verify Steel_DC_Ratio (0.725 from native steel_design) and RC_Rebar emitted
    prop_lines = [args for etype, args in entities.values() if etype == "IFCPROPERTYSINGLEVALUE"]
    assert any("'Steel_DC_Ratio'" in p and "IFCREAL(0.725)" in p for p in prop_lines)
    assert any("'RC_Rebar'" in p and "Uc=" in p for p in prop_lines)


def test_beam_cardinal_point_and_local_offset_placement(tmp_path: Path) -> None:
    model = _build_mixed_model()
    out_file = tmp_path / "offset_check.ifc"
    export_usm_to_ifc(model, out_file)

    entities = _parse_data_section(out_file.read_text(encoding="ascii"))

    # Locate BM_STEEL (N5=(0,0,3.6) -> N6=(6,0,3.6), h=0.4, cardinal_point=8, offset_local=(0,0,0.05))
    # CSI axes for +X beam: e1=(1,0,0), e2=(0,0,1), e3=(0,-1,0).
    # Shift = -0.5*0.4*e2 + 0.05*e3 = (0.0, -0.05, -0.2).
    # Relative to storey at z=3.6: local location = (0.0, -0.05, -0.2).
    bm_steel_args = next(
        args
        for etype, args in entities.values()
        if etype == "IFCBEAM" and "'BM_STEEL'" in args
    )
    refs = [int(r) for r in _REF_TOKEN_RE.findall(_strip_step_strings(bm_steel_args))]
    # Refs order in IFCBEAM: OwnerHistory, ObjectPlacement, Representation
    lp_id = refs[1]
    lp_type, lp_args = entities[lp_id]
    assert lp_type == "IFCLOCALPLACEMENT"
    ax2p_id = [int(r) for r in _REF_TOKEN_RE.findall(lp_args)][1]
    _, ax2p_args = entities[ax2p_id]
    pt_id, axis_id, ref_dir_id = [int(r) for r in _REF_TOKEN_RE.findall(ax2p_args)]

    _, pt_args = entities[pt_id]
    coords = [float(v) for v in pt_args.strip("()").split(",")]
    assert coords == pytest.approx([0.0, -0.05, -0.2], abs=1e-5)

    _, axis_args = entities[axis_id]
    axis_vec = [float(v) for v in axis_args.strip("()").split(",")]
    assert axis_vec == pytest.approx([1.0, 0.0, 0.0], abs=1e-5)

    _, ref_args = entities[ref_dir_id]
    ref_vec = [float(v) for v in ref_args.strip("()").split(",")]
    assert ref_vec == pytest.approx([0.0, -1.0, 0.0], abs=1e-5)


def test_empty_and_non_story_models_use_base_storey_fallback(tmp_path: Path) -> None:
    empty_model = UsmModel(meta=Meta(project="Empty"))
    out_empty = tmp_path / "empty.ifc"
    summary = export_usm_to_ifc(empty_model, out_empty)

    entities = _parse_data_section(out_empty.read_text(encoding="ascii"))
    storeys = [args for etype, args in entities.values() if etype == "IFCBUILDINGSTOREY"]
    assert len(storeys) == 1
    assert "'Base'" in storeys[0]
    assert summary["storey_count"] == 1
    assert summary["column_count"] == 0
    assert summary["beam_count"] == 0
    assert summary["member_count"] == 0
    assert summary["slab_count"] == 0
    assert summary["wall_count"] == 0
    # Must not emit empty containment or material relations
    assert all(etype != "IFCRELCONTAINEDINSPATIALSTRUCTURE" for etype, _ in entities.values())
    assert all(etype != "IFCRELASSOCIATESMATERIAL" for etype, _ in entities.values())

    # Space truss (no columns/walls/slabs -> extract_story_elevations returns [])
    truss_model = UsmModel(
        meta=Meta(project="SpaceTruss"),
        materials=[Material(id="Q355", type="steel", grade="Q355", e=2.06e8, nu=0.3, density=78.5)],
        sections=[Section(id="PIPE114x6", shape="pipe", dims={"od": 0.114, "tw": 0.006}, material_id="Q355")],
        nodes=[
            Node(id="T1", xyz=(0.0, 0.0, 5.0)),
            Node(id="T2", xyz=(4.0, 0.0, 5.0)),
        ],
        members=[
            Member(
                id="M1",
                i_node="T1",
                j_node="T2",
                section_id="PIPE114x6",
                role="truss",
                local_axes=compute_csi_axes((0.0, 0.0, 5.0), (4.0, 0.0, 5.0)),
            )
        ],
    )
    out_truss = tmp_path / "truss.ifc"
    truss_summary = export_usm_to_ifc(truss_model, out_truss)
    truss_entities = _parse_data_section(out_truss.read_text(encoding="ascii"))
    assert truss_summary["storey_count"] == 1
    assert truss_summary["member_count"] == 1
    assert any(etype == "IFCMEMBER" for etype, _ in truss_entities.values())
    assert any(etype == "IFCRELCONTAINEDINSPATIALSTRUCTURE" for etype, _ in truss_entities.values())


def test_slab_wall_extrusion_directions_and_tapered_section(tmp_path: Path) -> None:
    model = _build_mixed_model()
    model.sections.append(
        Section(
            id="TH(400~800)x250x10x16",
            shape="tapered",
            dims={"h_i": 0.4, "h_j": 0.8, "bf": 0.25, "tw": 0.01, "tf": 0.016},
            material_id="Q355",
        )
    )
    model.members.append(
        Member(
            id="BM_TAPERED",
            i_node="N5",
            j_node="N8",
            section_id="TH(400~800)x250x10x16",
            role="beam",
            local_axes=compute_csi_axes((0.0, 0.0, 3.6), (0.0, 6.0, 3.6)),
        )
    )
    out_file = tmp_path / "areas_and_tapered.ifc"
    summary = export_usm_to_ifc(model, out_file)

    assert summary["beam_count"] == 3
    entities = _parse_data_section(out_file.read_text(encoding="ascii"))

    # Verify tapered profile uses average depth 0.6 and width 0.25 in IFCRECTANGLEPROFILEDEF
    tapered_prof = [
        args
        for etype, args in entities.values()
        if etype == "IFCRECTANGLEPROFILEDEF" and "'TH(400~800)x250x10x16'" in args
    ]
    assert len(tapered_prof) == 1
    assert ",0.25,0.6" in tapered_prof[0]

    # Helper to fetch the IFCEXTRUDEDAREASOLID extrusion direction & depth for an element
    def _element_extrusion(etype_target: str, elem_name: str) -> tuple[list[float], float]:
        args = next(
            a for et, a in entities.values() if et == etype_target and f"'{elem_name}'" in a
        )
        refs = [int(r) for r in _REF_TOKEN_RE.findall(_strip_step_strings(args))]
        prod_shape_id = refs[2]
        shape_rep_id = [int(r) for r in _REF_TOKEN_RE.findall(entities[prod_shape_id][1])][0]
        solid_id = [int(r) for r in _REF_TOKEN_RE.findall(entities[shape_rep_id][1])][1]
        solid_args = entities[solid_id][1]
        solid_refs = [int(r) for r in _REF_TOKEN_RE.findall(solid_args)]
        dir_id = solid_refs[2]
        depth = float(solid_args.split(",")[-1])
        dir_vec = [float(v) for v in entities[dir_id][1].strip("()").split(",")]
        return dir_vec, depth

    slab_dir, slab_depth = _element_extrusion("IFCSLAB", "SLAB_1")
    assert slab_dir == pytest.approx([0.0, 0.0, -1.0], abs=1e-6)
    assert slab_depth == pytest.approx(0.15, abs=1e-6)

    wall_dir, wall_depth = _element_extrusion("IFCWALL", "WALL_1")
    assert wall_dir == pytest.approx([0.0, 0.0, 1.0], abs=1e-6)
    assert wall_depth == pytest.approx(0.25, abs=1e-6)
