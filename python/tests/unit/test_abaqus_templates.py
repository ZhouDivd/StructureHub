"""Unit tests for Abaqus 2025 Python 3.10 joint template generators."""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from structai.abaqus.handoff import (
    JointHandoffSpec,
    JointType,
    extract_joint_handoff,
    save_handoff_spec,
)
from structai.abaqus.templates import (
    generate_beam_column_box_script,
    generate_tubular_ch_brace_script,
    generate_welded_hollow_sphere_script,
    get_template_generator,
)
from structai.abaqus.templates.beam_column_box import (
    generate_abaqus_script as bcb_gen,
)
from structai.abaqus.templates.tubular_ch_brace import (
    generate_abaqus_script as tcb_gen,
)
from structai.abaqus.templates.welded_hollow_sphere import (
    generate_abaqus_script as whs_gen,
)
from structai.usm import (
    LoadPattern,
    Loads,
    Material,
    Member,
    MemberForceResult,
    Meta,
    Node,
    PointLoad,
    Section,
    UsmModel,
    UsmResults,
    compute_csi_axes,
)


def _fr(p_val: float, v2_val: float = 0.0, m3_i: float = 0.0, m3_j: float = 0.0) -> MemberForceResult:
    return MemberForceResult(
        stations=[0.0, 2.0],
        p=[p_val, p_val],
        v2=[v2_val, v2_val],
        v3=[0.0, 0.0],
        t=[0.0, 0.0],
        m2=[0.0, 0.0],
        m3=[m3_i, m3_j],
    )


def _member(
    mid: str,
    ni: Node,
    nj: Node,
    section_id: str,
    role: str,
) -> Member:
    return Member(
        id=mid,
        i_node=ni.id,
        j_node=nj.id,
        section_id=section_id,
        role=role,  # type: ignore[arg-type]
        local_axes=compute_csi_axes(ni.xyz, nj.xyz),
    )


def _make_sphere_usm() -> UsmModel:
    mat = Material(id="Q355B", type="steel", grade="Q355B", e=2.06e8, nu=0.3, density=78.5, fy=355000.0)
    sec_pipe = Section(
        id="P140x6",
        shape="pipe",
        dims={"od": 0.140, "tw": 0.006},
        material_id="Q355B",
    )
    n0 = Node(id="N0", xyz=(0.0, 0.0, 5.0))
    n1 = Node(id="N1", xyz=(2.0, 0.0, 5.0))
    n2 = Node(id="N2", xyz=(-2.0, 0.0, 5.0))
    n3 = Node(id="N3", xyz=(0.0, 2.0, 5.0))
    n4 = Node(id="N4", xyz=(0.0, -2.0, 5.0))
    n5 = Node(id="N5", xyz=(0.0, 0.0, 3.0))
    members = [
        _member("M1", n0, n1, "P140x6", "truss"),
        _member("M2", n0, n2, "P140x6", "truss"),
        _member("M3", n0, n3, "P140x6", "truss"),
        _member("M4", n0, n4, "P140x6", "truss"),
        _member("M5", n5, n0, "P140x6", "truss"),
    ]
    mf = {
        "M1": _fr(120.0),
        "M2": _fr(120.0),
        "M3": _fr(-80.0),
        "M4": _fr(-80.0),
        "M5": _fr(-50.0),
    }
    return UsmModel(
        meta=Meta(project="TestSphere"),
        materials=[mat],
        sections=[sec_pipe],
        nodes=[n0, n1, n2, n3, n4, n5],
        members=members,
        load_patterns=[LoadPattern(id="DEAD", type="dead", self_weight_factor=1.0)],
        loads=Loads(
            point=[PointLoad(node_id="N0", pattern="DEAD", forces=(0.0, 0.0, -50.0, 0.0, 0.0, 0.0))]
        ),
        results=UsmResults(member_forces={"DEAD": mf}),
    )


def _make_tubular_usm() -> UsmModel:
    mat = Material(id="Q355B", type="steel", grade="Q355B", e=2.06e8, nu=0.3, density=78.5, fy=355000.0)
    sec_ch = Section(
        id="P219x10",
        shape="pipe",
        dims={"od": 0.219, "tw": 0.010},
        material_id="Q355B",
    )
    sec_br = Section(
        id="P114x6",
        shape="pipe",
        dims={"od": 0.114, "tw": 0.006},
        material_id="Q355B",
    )
    n0 = Node(id="N0", xyz=(0.0, 0.0, 0.0))
    n1 = Node(id="N1", xyz=(3.0, 0.0, 0.0))
    n2 = Node(id="N2", xyz=(-3.0, 0.0, 0.0))
    n3 = Node(id="N3", xyz=(1.5, 0.0, 1.5))
    n4 = Node(id="N4", xyz=(-1.5, 0.0, 1.5))
    members = [
        _member("CH1", n2, n0, "P219x10", "beam"),
        _member("CH2", n0, n1, "P219x10", "beam"),
        _member("BR1", n0, n3, "P114x6", "brace"),
        _member("BR2", n0, n4, "P114x6", "brace"),
    ]
    mf = {
        "CH1": _fr(300.0),
        "CH2": _fr(100.0),
        "BR1": _fr(141.421),
        "BR2": _fr(-141.421),
    }
    return UsmModel(
        meta=Meta(project="TestTubular"),
        materials=[mat],
        sections=[sec_ch, sec_br],
        nodes=[n0, n1, n2, n3, n4],
        members=members,
        load_patterns=[LoadPattern(id="DEAD", type="dead", self_weight_factor=1.0)],
        results=UsmResults(member_forces={"DEAD": mf}),
    )


def _make_beam_column_usm() -> UsmModel:
    mat = Material(id="Q355B", type="steel", grade="Q355B", e=2.06e8, nu=0.3, density=78.5, fy=355000.0)
    sec_col = Section(
        id="BOX400x400x16",
        shape="box",
        dims={"h": 0.400, "b": 0.400, "tw": 0.016, "tf": 0.016},
        material_id="Q355B",
    )
    sec_bm = Section(
        id="HW400x200x8x13",
        shape="i_section",
        dims={"h": 0.400, "bf": 0.200, "tw": 0.008, "tf": 0.013},
        material_id="Q355B",
    )
    n0 = Node(id="N0", xyz=(0.0, 0.0, 4.0))
    n1 = Node(id="N1", xyz=(0.0, 0.0, 0.0))
    n2 = Node(id="N2", xyz=(0.0, 0.0, 8.0))
    n3 = Node(id="N3", xyz=(3.0, 0.0, 4.0))
    n4 = Node(id="N4", xyz=(-3.0, 0.0, 4.0))
    n5 = Node(id="N5", xyz=(0.0, 3.0, 4.0))
    members = [
        _member("COL_BOT", n1, n0, "BOX400x400x16", "column"),
        _member("COL_TOP", n0, n2, "BOX400x400x16", "column"),
        _member("BM_PX", n0, n3, "HW400x200x8x13", "beam"),
        _member("BM_NX", n0, n4, "HW400x200x8x13", "beam"),
        _member("BM_PY", n0, n5, "BOX400x400x16", "beam"),
    ]
    mf = {
        "COL_BOT": _fr(-600.0, 20.0, 40.0, -40.0),
        "COL_TOP": _fr(-400.0, 10.0, 20.0, -20.0),
        "BM_PX": _fr(10.0, -100.0, -80.0, 0.0),
        "BM_NX": _fr(10.0, -100.0, -80.0, 0.0),
        "BM_PY": _fr(0.0),
    }
    return UsmModel(
        meta=Meta(project="TestBoxCol"),
        materials=[mat],
        sections=[sec_col, sec_bm],
        nodes=[n0, n1, n2, n3, n4, n5],
        members=members,
        load_patterns=[LoadPattern(id="DEAD", type="dead", self_weight_factor=1.0)],
        results=UsmResults(member_forces={"DEAD": mf}),
    )


def _assert_common_abaqus_script_validity(script: str) -> None:
    assert script.isascii(), "Generated Abaqus script must be strictly ASCII"
    tree = ast.parse(script)

    imported_roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported_roots.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported_roots.add(node.module.split(".")[0])

    assert "structai" not in imported_roots
    assert "numpy" not in imported_roots
    assert "pydantic" not in imported_roots
    assert {"json", "math", "abaqus", "abaqusConstants", "part", "mesh", "job"}.issubset(imported_roots)

    for token in (
        "Elastic(",
        "Plastic(",
        "m.Tie(",
        "main=",
        "secondary=",
        "positionToleranceMethod=",
        "m.Coupling(",
        "couplingType=KINEMATIC",
        "EncastreBC(",
        "ConcentratedForce(",
        "Moment(",
        "StaticStep(",
        "nlgeom=OFF",
        "FieldOutputRequest(",
        "('S', 'U', 'PEEQ', 'RF')",
        "S4R",
        "S3",
        "writeInput(",
        "submit(",
        "waitForCompletion(",
    ):
        assert token in script, f"Missing required Abaqus construct: {token}"


def test_registry_exports_and_lookup() -> None:
    assert get_template_generator(JointType.WELDED_HOLLOW_SPHERE) is whs_gen
    assert get_template_generator("welded_hollow_sphere") is generate_welded_hollow_sphere_script
    assert get_template_generator(JointType.TUBULAR_CH_BRACE) is tcb_gen
    assert get_template_generator("tubular_ch_brace") is generate_tubular_ch_brace_script
    assert get_template_generator(JointType.BEAM_COLUMN_BOX) is bcb_gen
    assert get_template_generator("beam_column_box") is generate_beam_column_box_script

    with pytest.raises(ValueError):
        get_template_generator("unknown_joint_type")


def test_welded_hollow_sphere_template_and_units(tmp_path: Path) -> None:
    usm = _make_sphere_usm()
    spec: JointHandoffSpec = extract_joint_handoff(
        usm,
        node_id="N0",
        case_name="DEAD",
        joint_type=JointType.WELDED_HOLLOW_SPHERE,
        geometry_overrides={"D_mm": 550.0, "t_mm": 16.0, "has_rib": 1.0, "rib_t_mm": 16.0},
    )
    assert spec.unit_system == "N-mm-MPa"
    assert spec.material_e_mpa == pytest.approx(206000.0)
    assert spec.material_fy_mpa == pytest.approx(355.0)
    assert spec.stubs[0].dims_mm["od"] == pytest.approx(140.0)
    assert spec.stubs[0].dims_mm["tw"] == pytest.approx(6.0)
    assert spec.external_point_load_N[2] == pytest.approx(-50000.0)

    spec_dir = tmp_path / "中文目录"
    spec_path = save_handoff_spec(spec, spec_dir / "sphere_spec.json")
    loaded = json.loads(spec_path.read_text(encoding="utf-8"))
    assert loaded["node_id"] == "N0"

    script = generate_welded_hollow_sphere_script(str(spec_path), "Job_WHS_01", num_cpus=4)
    _assert_common_abaqus_script_validity(script)
    assert "BaseShellRevolve" in script
    assert "SphereRib" in script
    assert "dot < -0.99999" in script
    assert 'JOB_NAME = "Job_WHS_01"' in script
    assert "NUM_CPUS = 4" in script


def test_tubular_ch_brace_template_and_units(tmp_path: Path) -> None:
    usm = _make_tubular_usm()
    spec = extract_joint_handoff(
        usm,
        node_id="N0",
        case_name="DEAD",
        joint_type=JointType.TUBULAR_CH_BRACE,
    )
    assert spec.geometry_params_mm["chord_od_mm"] == pytest.approx(219.0)
    assert spec.geometry_params_mm["chord_tw_mm"] == pytest.approx(10.0)

    spec_path = save_handoff_spec(spec, tmp_path / "tubular_spec.json")
    script = generate_tubular_ch_brace_script(str(spec_path), "Job_TCB_01", num_cpus=2)
    _assert_common_abaqus_script_validity(script)
    assert "MainChord" in script
    assert "BraceStub_" in script
    assert "_find_chord_pair" in script


def test_beam_column_box_template_and_units(tmp_path: Path) -> None:
    usm = _make_beam_column_usm()
    spec = extract_joint_handoff(
        usm,
        node_id="N0",
        case_name="DEAD",
        joint_type=JointType.BEAM_COLUMN_BOX,
    )
    assert spec.geometry_params_mm["col_h_mm"] == pytest.approx(400.0)
    assert spec.geometry_params_mm["col_b_mm"] == pytest.approx(400.0)
    assert spec.geometry_params_mm["col_t_mm"] == pytest.approx(16.0)
    assert spec.anchor_stub_member_id == "COL_BOT"

    bm_px = next(s for s in spec.stubs if s.member_id == "BM_PX")
    assert bm_px.dims_mm["h"] == pytest.approx(400.0)
    assert bm_px.dims_mm["bf"] == pytest.approx(200.0)
    assert bm_px.force_on_joint_global_N[2] == pytest.approx(-100000.0)

    spec_path = save_handoff_spec(spec, tmp_path / "beam_col_spec.json")
    script = generate_beam_column_box_script(str(spec_path), "Job_BCB_01", num_cpus=2)
    _assert_common_abaqus_script_validity(script)
    assert "BoxColumn" in script
    assert "Diaphragm" in script
    assert "_make_i_beam_part" in script
    assert "_make_rect_shell_part" in script


def test_beam_column_box_top_story_cap_plate(tmp_path: Path) -> None:
    """Top-story joint (no upper column) terminates at beam top and adds CapPlate."""
    usm = _make_beam_column_usm()
    spec = extract_joint_handoff(
        usm,
        node_id="N0",
        case_name="DEAD",
        joint_type=JointType.BEAM_COLUMN_BOX,
    )
    spec.stubs = [s for s in spec.stubs if s.member_id != "COL_TOP"]
    spec.geometry_params_mm["use_solid_elements"] = 1.0
    spec_path = save_handoff_spec(spec, tmp_path / "top_story_spec.json")
    script = generate_beam_column_box_script(str(spec_path), "Job_BCB_TOP", num_cpus=2)
    _assert_common_abaqus_script_validity(script)
    assert "CapPlate" in script
    assert "Tie_CapPlate" in script
    assert "col_top_h = col_half_h if top_col_idx is not None else z_tos" in script


def test_concrete_solid_joint_auto_governing_and_c3d8r_script(tmp_path: Path) -> None:
    """RC joints auto-infer CONCRETE_SOLID (C3D8R), concrete E/fc, and governing combo."""
    from structai.abaqus.templates import get_template_generator
    from structai.usm import Combination, gb_concrete

    mat = gb_concrete("C30")
    sec_col = Section(
        id="COL600x600",
        shape="rect",
        dims={"b": 0.60, "h": 0.60},
        material_id=mat.id,
    )
    sec_bm = Section(
        id="BM300x600",
        shape="rect",
        dims={"b": 0.30, "h": 0.60},
        material_id=mat.id,
    )
    n0 = Node(id="N0", xyz=(0.0, 0.0, 4.0))
    n1 = Node(id="N1", xyz=(0.0, 0.0, 0.0))
    n2 = Node(id="N2", xyz=(0.0, 0.0, 8.0))
    n3 = Node(id="N3", xyz=(3.0, 0.0, 4.0))
    n4 = Node(id="N4", xyz=(-3.0, 0.0, 4.0))
    members = [
        _member("COL_BOT", n1, n0, sec_col.id, "column"),
        _member("COL_TOP", n0, n2, sec_col.id, "column"),
        _member("BM_PX", n0, n3, sec_bm.id, "beam"),
        _member("BM_NX", n0, n4, sec_bm.id, "beam"),
    ]
    # Balanced primary DEAD & LIVE forces at N0 (2 symmetric beams + 2 columns)
    mf_dead = {
        "BM_PX": _fr(0.0, v2_val=-80.0, m3_i=-60.0),
        "BM_NX": _fr(0.0, v2_val=-80.0, m3_i=-60.0),
        "COL_TOP": _fr(-200.0),
        "COL_BOT": _fr(-360.0),
    }
    mf_live = {
        "BM_PX": _fr(0.0, v2_val=-50.0, m3_i=-40.0),
        "BM_NX": _fr(0.0, v2_val=-50.0, m3_i=-40.0),
        "COL_TOP": _fr(-100.0),
        "COL_BOT": _fr(-200.0),
    }
    usm = UsmModel(
        meta=Meta(project="TestConcreteSolid"),
        materials=[mat],
        sections=[sec_col, sec_bm],
        nodes=[n0, n1, n2, n3, n4],
        members=members,
        combinations=[
            Combination(id="YJK_C1", factors={"DEAD": 1.3, "LIVE": 1.5}, code="YJK"),
            Combination(id="YJK_C2", factors={"DEAD": 1.0, "LIVE": 0.5}, code="YJK"),
        ],
        results=UsmResults(member_forces={"DEAD": mf_dead, "LIVE": mf_live}),
    )

    spec = extract_joint_handoff(usm, node_id="N0", case_name="__governing__")
    assert spec.joint_type == JointType.CONCRETE_SOLID
    assert spec.case_name == "YJK_C1"
    assert spec.material_e_mpa == pytest.approx(30000.0, rel=1e-3)
    assert spec.material_nu == pytest.approx(0.2)
    assert spec.material_fy_mpa == pytest.approx(14.3, rel=1e-2)
    assert spec.equilibrium.is_balanced

    # Check factored forces from YJK_C1: 1.3*(-200) + 1.5*(-100) = -410 kN on COL_TOP
    col_top_stub = next(s for s in spec.stubs if s.member_id == "COL_TOP")
    assert col_top_stub.forces_local_kN_kNm["P"] == pytest.approx(-410.0)

    spec_path = save_handoff_spec(spec, tmp_path / "rc_solid_spec.json")
    gen = get_template_generator(spec.joint_type)
    script = gen(str(spec_path), "Job_RC_01", num_cpus=2)
    _assert_common_abaqus_script_validity(script)
    assert "C3D8R" in script
    assert "ConcreteColumn" in script
    assert "ConcreteBeamStub_" in script
    assert "Sec_SolidConcrete" in script
    assert "Diaphragm" not in script
