"""Unit tests for GB 50011 global seismic checks, GB 50010 RC design checks, and run_code_checks."""

from __future__ import annotations

from pathlib import Path

import pytest

import structai.codes as codes_pkg
from structai.codes import (
    DRIFT_LIMIT_DENOMINATORS,
    CheckStatus,
    SteelMemberCheck,
    StructureSystem,
    check_displacement_ratios,
    check_grid_deflection,
    check_period_ratio,
    check_rc_members_from_usm,
    check_story_drifts,
    infer_structure_system,
    parse_etabs_rc_design_table,
    run_code_checks,
    run_global_checks,
)
from structai.usm import (
    Area,
    Combination,
    DisplacementResult,
    LoadPattern,
    Member,
    MemberForceResult,
    Meta,
    ModalResult,
    Node,
    ReactionResult,
    StoryDriftResult,
    UsmModel,
    UsmResults,
    compute_csi_axes,
    gb_concrete,
    gb_steel,
    load_usm,
    parse_section,
)


def _make_rc_frame_model(
    *,
    col_p: float = -1800.0,
    col_v2: float = 120.0,
    col_m3: float = 180.0,
    beam_v2: float = 250.0,
    beam_m3: float = 200.0,
    drift_x: float = 1.0 / 700.0,
    u1_corner_a: float = 0.010,
    u1_corner_b: float = 0.010,
    t3_over_t1: float = 0.75,
) -> UsmModel:
    mat_c30 = gb_concrete("C30")
    sec_col = parse_section("500x500", mat_c30.id).model_copy(update={"id": "COL_500x500"})
    sec_beam = parse_section("300x600", mat_c30.id).model_copy(update={"id": "BEAM_300x600"})

    coords = {
        "N1": (0.0, 0.0, 0.0),
        "N2": (6.0, 0.0, 0.0),
        "N3": (0.0, 6.0, 0.0),
        "N4": (6.0, 6.0, 0.0),
        "N5": (0.0, 0.0, 3.6),
        "N6": (6.0, 0.0, 3.6),
        "N7": (0.0, 6.0, 3.6),
        "N8": (6.0, 6.0, 3.6),
    }
    nodes = [
        Node(
            id=nid,
            xyz=xyz,
            restraint=(True, True, True, True, True, True) if xyz[2] == 0.0 else (False,) * 6,
        )
        for nid, xyz in coords.items()
    ]

    def _mem(mid: str, ni: str, nj: str, sid: str, role: str) -> Member:
        return Member(
            id=mid,
            i_node=ni,
            j_node=nj,
            section_id=sid,
            role=role,  # type: ignore[arg-type]
            local_axes=compute_csi_axes(coords[ni], coords[nj]),
        )

    members = [
        _mem("C1", "N1", "N5", sec_col.id, "column"),
        _mem("C2", "N2", "N6", sec_col.id, "column"),
        _mem("B1", "N5", "N6", sec_beam.id, "beam"),
    ]
    areas = [
        Area(
            id="SLAB1",
            node_ids=["N5", "N6", "N8", "N7"],
            type="slab",
            thickness=0.12,
            material_id=mat_c30.id,
        )
    ]

    t1 = 0.80
    t2 = 0.72
    t3 = t1 * t3_over_t1
    modal = [
        ModalResult(mode=1, period_s=t1, frequency_hz=1.0 / t1),
        ModalResult(mode=2, period_s=t2, frequency_hz=1.0 / t2),
        ModalResult(mode=3, period_s=t3, frequency_hz=1.0 / t3),
    ]

    drifts = {
        "DEAD": [StoryDriftResult(story="Story1", direction="X", drift=0.0001, z=3.6)],
        "WIND_X": [StoryDriftResult(story="Story1", direction="X", drift=drift_x, z=3.6)],
    }

    zero_d = DisplacementResult(u1=0.0, u2=0.0, u3=0.0, r1=0.0, r2=0.0, r3=0.0)
    node_disps = {
        "DEAD": {nid: zero_d for nid in coords},
        "WIND_X": {
            "N1": zero_d,
            "N2": zero_d,
            "N3": zero_d,
            "N4": zero_d,
            "N5": DisplacementResult(u1=u1_corner_a, u2=0.0, u3=0.0, r1=0.0, r2=0.0, r3=0.0),
            "N6": DisplacementResult(u1=u1_corner_a, u2=0.0, u3=0.0, r1=0.0, r2=0.0, r3=0.0),
            "N7": DisplacementResult(u1=u1_corner_b, u2=0.0, u3=0.0, r1=0.0, r2=0.0, r3=0.0),
            "N8": DisplacementResult(u1=u1_corner_b, u2=0.0, u3=0.0, r1=0.0, r2=0.0, r3=0.0),
        },
    }

    member_forces = {
        "ULS_1.3D_1.5W": {
            "C1": MemberForceResult(
                stations=[0.0, 1.8, 3.6],
                p=[col_p, col_p, col_p],
                v2=[col_v2, col_v2, col_v2],
                v3=[0.0, 0.0, 0.0],
                t=[0.0, 0.0, 0.0],
                m2=[0.0, 0.0, 0.0],
                m3=[-col_m3, 0.0, col_m3],
            ),
            "C2": MemberForceResult(
                stations=[0.0, 3.6],
                p=[-900.0, -900.0],
                v2=[60.0, 60.0],
                v3=[0.0, 0.0],
                t=[0.0, 0.0],
                m2=[0.0, 0.0],
                m3=[90.0, -90.0],
            ),
            "B1": MemberForceResult(
                stations=[0.0, 3.0, 6.0],
                p=[0.0, 0.0, 0.0],
                v2=[beam_v2, 0.0, -beam_v2],
                v3=[0.0, 0.0, 0.0],
                t=[0.0, 0.0, 0.0],
                m2=[0.0, 0.0, 0.0],
                m3=[-beam_m3, 120.0, -beam_m3],
            ),
        }
    }

    return UsmModel(
        meta=Meta(project="Test_RC_Frame"),
        materials=[mat_c30],
        sections=[sec_col, sec_beam],
        nodes=nodes,
        members=members,
        areas=areas,
        load_patterns=[
            LoadPattern(id="DEAD", type="dead", self_weight_factor=1.0),
            LoadPattern(id="WIND_X", type="wind", self_weight_factor=0.0),
        ],
        combinations=[
            Combination(id="ULS_1.3D_1.5W", factors={"DEAD": 1.3, "WIND_X": 1.5}, code="GB50009")
        ],
        results=UsmResults(
            modal=modal,
            base_reactions={"DEAD": ReactionResult(fx=0, fy=0, fz=2400, mx=0, my=0, mz=0)},
            node_displacements=node_disps,
            member_forces=member_forces,
            story_drifts=drifts,
        ),
    )


def test_infer_structure_system_all_categories() -> None:
    rc_frame = _make_rc_frame_model()
    assert infer_structure_system(rc_frame) == StructureSystem.RC_FRAME

    # RC wall-frame: has wall areas AND column members
    wall_frame = rc_frame.model_copy(
        update={
            "areas": rc_frame.areas
            + [
                Area(
                    id="W1",
                    node_ids=["N1", "N2", "N6", "N5"],
                    type="wall",
                    thickness=0.25,
                    material_id="C30",
                )
            ]
        }
    )
    assert infer_structure_system(wall_frame) == StructureSystem.RC_WALL_FRAME

    # RC shear wall: has wall areas and NO column members
    shear_wall = wall_frame.model_copy(
        update={"members": [m for m in wall_frame.members if m.role == "beam"]}
    )
    assert infer_structure_system(shear_wall) == StructureSystem.RC_SHEAR_WALL

    # Steel frame
    mat_s = gb_steel("Q355")
    sec_h = parse_section("H400x200x8x12", mat_s.id).model_copy(update={"id": "H400"})
    steel_frame = rc_frame.model_copy(
        update={
            "materials": [mat_s],
            "sections": [sec_h],
            "members": [m.model_copy(update={"section_id": "H400"}) for m in rc_frame.members],
            "areas": [],
        }
    )
    assert infer_structure_system(steel_frame) == StructureSystem.STEEL_FRAME

    # Space grid (truss / pipe)
    sec_pipe = parse_section("P108x8", mat_s.id).model_copy(update={"id": "P108"})
    grid = steel_frame.model_copy(
        update={
            "sections": [sec_pipe],
            "members": [
                m.model_copy(update={"section_id": "P108", "role": "truss"})
                for m in steel_frame.members
            ],
        }
    )
    assert infer_structure_system(grid) == StructureSystem.SPACE_GRID

    # Verify against repository example models if available
    repo_root = Path(__file__).resolve().parents[3]
    examples = {
        "frame_3story_usm.json": StructureSystem.RC_FRAME,
        "grid_10x10_usm.json": StructureSystem.SPACE_GRID,
        "wall_frame_6story_usm.json": StructureSystem.RC_WALL_FRAME,
    }
    for fname, expected in examples.items():
        path = repo_root / "examples" / fname
        if path.is_file():
            assert infer_structure_system(load_usm(path)) == expected


def test_check_period_ratio_pass_warn_fail_and_none() -> None:
    model_pass = _make_rc_frame_model(t3_over_t1=0.78)
    chk_pass = check_period_ratio(model_pass)
    assert chk_pass is not None
    assert chk_pass.tt_over_t1 == pytest.approx(0.78)
    assert chk_pass.status == CheckStatus.PASS

    model_warn = _make_rc_frame_model(t3_over_t1=0.87)
    chk_warn = check_period_ratio(model_warn)
    assert chk_warn is not None
    assert chk_warn.status == CheckStatus.WARN

    model_fail = _make_rc_frame_model(t3_over_t1=0.96)
    chk_fail = check_period_ratio(model_fail)
    assert chk_fail is not None
    assert chk_fail.status == CheckStatus.FAIL

    # Fewer than 3 modes returns None
    model_short = model_pass.model_copy(
        update={
            "results": model_pass.results.model_copy(update={"modal": model_pass.results.modal[:2]})  # type: ignore[union-attr]
        }
    )
    assert check_period_ratio(model_short) is None


def test_check_story_drifts_all_systems_and_exceedance() -> None:
    # By default DEAD is skipped when WIND_X exists
    model_ok = _make_rc_frame_model(drift_x=1.0 / 700.0)
    drifts_ok = check_story_drifts(model_ok, StructureSystem.RC_FRAME)
    assert len(drifts_ok) == 1
    assert drifts_ok[0].case_name == "WIND_X"
    assert drifts_ok[0].limit_denominator == pytest.approx(550.0)
    assert drifts_ok[0].utilization == pytest.approx(550.0 / 700.0)
    assert drifts_ok[0].status == CheckStatus.PASS

    # Check all systems against exact denominator 1 / (denom - 50) -> FAIL
    for sys_type, denom in DRIFT_LIMIT_DENOMINATORS.items():
        model_fail = _make_rc_frame_model(drift_x=1.0 / (denom - 50.0))
        checks = check_story_drifts(model_fail, sys_type)
        assert len(checks) == 1
        assert checks[0].limit_denominator == pytest.approx(denom)
        assert checks[0].utilization > 1.0
        assert checks[0].status == CheckStatus.FAIL


def test_check_displacement_ratios_torsional_irregularity() -> None:
    # Symmetric: corner_a = 10mm, corner_b = 10mm -> ratio = 1.0 (PASS)
    m_sym = _make_rc_frame_model(u1_corner_a=0.010, u1_corner_b=0.010)
    r_sym = check_displacement_ratios(m_sym)
    assert len(r_sym) == 1  # Y direction has avg=0 <= 1e-3 mm so skipped
    assert r_sym[0].direction == "X"
    assert r_sym[0].disp_ratio == pytest.approx(1.0)
    assert r_sym[0].status == CheckStatus.PASS

    # Moderate torsion: 10mm vs 20mm -> avg=15mm, max=20mm -> ratio=1.333 (WARN > 1.2)
    m_warn = _make_rc_frame_model(u1_corner_a=0.010, u1_corner_b=0.020)
    r_warn = check_displacement_ratios(m_warn)
    assert r_warn[0].disp_ratio == pytest.approx(20.0 / 15.0)
    assert r_warn[0].status == CheckStatus.WARN

    # Severe torsion: 5mm vs 25mm -> avg=15mm, max=25mm -> ratio=1.667 (> 1.5 FAIL)
    m_fail = _make_rc_frame_model(u1_corner_a=0.005, u1_corner_b=0.025)
    r_fail = check_displacement_ratios(m_fail)
    assert r_fail[0].disp_ratio == pytest.approx(25.0 / 15.0)
    assert r_fail[0].status == CheckStatus.FAIL


def test_check_grid_deflection_pass_and_fail() -> None:
    mat_s = gb_steel("Q355")
    sec_p = parse_section("P108x8", mat_s.id)
    nodes = [
        Node(id="N1", xyz=(0.0, 0.0, 0.0), restraint=(True, True, True, False, False, False)),
        Node(id="N2", xyz=(10.0, 0.0, 0.0)),
        Node(id="N3", xyz=(10.0, 12.0, 0.0)),
        Node(id="N4", xyz=(0.0, 12.0, 0.0)),
    ]
    mem = Member(
        id="T1",
        i_node="N1",
        j_node="N2",
        section_id=sec_p.id,
        role="truss",
        local_axes=compute_csi_axes((0.0, 0.0, 0.0), (10.0, 0.0, 0.0)),
    )
    # L_short = 10.0 m -> limit = 10000 / 250 = 40.0 mm
    grid_ok = UsmModel(
        meta=Meta(project="GridTest"),
        materials=[mat_s],
        sections=[sec_p],
        nodes=nodes,
        members=[mem],
        results=UsmResults(
            node_displacements={
                "SLS_1.0D_1.0L": {
                    "N2": DisplacementResult(u1=0.0, u2=0.0, u3=-0.025, r1=0.0, r2=0.0, r3=0.0)
                }
            }
        ),
    )
    res_ok = check_grid_deflection(grid_ok)
    assert res_ok is not None
    assert res_ok["limit_mm"] == pytest.approx(40.0)
    assert res_ok["max_deflection_mm"] == pytest.approx(25.0)
    assert res_ok["status"] == "PASS"

    grid_fail = grid_ok.model_copy(
        update={
            "results": UsmResults(
                node_displacements={
                    "SLS_1.0D_1.0L": {
                        "N2": DisplacementResult(u1=0.0, u2=0.0, u3=-0.048, r1=0.0, r2=0.0, r3=0.0)
                    }
                }
            )
        }
    )
    summary_fail = run_global_checks(grid_fail)
    assert summary_fail.structure_system == StructureSystem.SPACE_GRID
    assert summary_fail.deflection_check_mm is not None
    assert summary_fail.deflection_check_mm["status"] == "FAIL"
    assert summary_fail.overall_status == CheckStatus.FAIL


def test_parse_etabs_rc_design_table() -> None:
    rows = [
        {
            "Story": "Story1",
            "Frame": "C1",
            "UniqueName": "C1",
            "DesignSect": "COL_500x500",
            "MatProp": "C30",
            "Combo": "ULS_1.3D_1.5W",
            "As": 2400.0,
            "AsPct": 0.96,
            "PMMRatio": 0.72,
            "ShearRatio": 0.45,
            "AxialRatio": 0.58,
            "AxialLimit": 0.85,
        },
        {
            "Story": "Story1",
            "Frame": "B1",
            "UniqueName": "B1",
            "DesignSect": "BEAM_300x600",
            "MatProp": "C30",
            "Combo": "ULS_1.3D_1.5L",
            "As": 1850.0,
            "AsPct": 1.10,
            "PMMRatio": 0.88,
            "ShearRatio": 1.08,
            "AxialRatio": 0.0,
        },
    ]
    checks = parse_etabs_rc_design_table(rows, member_role_map={"C1": "column", "B1": "beam"})
    assert len(checks) == 2

    c1, b1 = checks
    assert c1.source == "etabs_gb50010"
    assert c1.member_id == "C1"
    assert c1.role == "column"
    assert c1.as_req_mm2 == pytest.approx(2400.0)
    assert c1.axial_compression_ratio == pytest.approx(0.58)
    assert c1.governing_ratio == pytest.approx(0.72)
    assert c1.status == CheckStatus.PASS

    assert b1.member_id == "B1"
    assert b1.role == "beam"
    assert b1.shear_ratio == pytest.approx(1.08)
    assert b1.governing_ratio == pytest.approx(1.08)
    assert b1.status == CheckStatus.FAIL


def test_check_rc_members_from_usm_hand_calc_match() -> None:
    model = _make_rc_frame_model(
        col_p=-1800.0,
        col_v2=120.0,
        col_m3=180.0,
        beam_v2=250.0,
        beam_m3=200.0,
    )
    checks = check_rc_members_from_usm(model, StructureSystem.RC_FRAME, seismic_grade=3)
    by_id = {c.member_id: c for c in checks}

    # Column C1: 500x500, C30 (fc=14.3 MPa, ft=1.43 MPa), h0=460 mm
    c1 = by_id["C1"]
    assert c1.source == "usm_analytical"
    assert c1.axial_limit == pytest.approx(0.85)
    expected_nu = 1800.0 * 1000.0 / (14.3 * 500.0 * 500.0)
    expected_vcap = 0.7 * 1.43 * 500.0 * 460.0 / 1000.0
    assert c1.axial_compression_ratio == pytest.approx(expected_nu)
    assert c1.shear_ratio == pytest.approx(120.0 / expected_vcap)
    assert c1.status == CheckStatus.PASS

    # Beam B1: 300x600, C30 (fc=14.3 MPa, beta_c=1.0), h0=560 mm, fy=360 MPa
    b1 = by_id["B1"]
    expected_as = 200.0e6 / (0.9 * 360.0 * 560.0)
    expected_vlim = 0.25 * 1.0 * 14.3 * 300.0 * 560.0 / 1000.0
    assert b1.as_req_mm2 == pytest.approx(expected_as)
    assert b1.shear_ratio == pytest.approx(250.0 / expected_vlim)
    assert b1.status == CheckStatus.PASS

    # High axial load -> column fails axial compression limit (nu > 0.85)
    model_fail = _make_rc_frame_model(col_p=-3500.0)
    c1_fail = {
        c.member_id: c
        for c in check_rc_members_from_usm(model_fail, StructureSystem.RC_FRAME, seismic_grade=3)
    }["C1"]
    assert c1_fail.axial_compression_ratio == pytest.approx(3500.0 * 1000.0 / (14.3 * 250000.0))
    assert c1_fail.axial_compression_ratio > 0.85
    assert c1_fail.status == CheckStatus.FAIL


def test_run_code_checks_end_to_end(monkeypatch: pytest.MonkeyPatch) -> None:
    # 1. RC frame with failing drift and failing torsional ratio
    model_fail = _make_rc_frame_model(
        drift_x=1.0 / 400.0,
        u1_corner_a=0.005,
        u1_corner_b=0.025,
        t3_over_t1=0.95,
    )
    report = run_code_checks(model_fail)
    assert report.project == "Test_RC_Frame"
    assert report.structure_system == StructureSystem.RC_FRAME
    assert report.overall_status == CheckStatus.FAIL
    assert report.counts["rc_total"] == 3
    assert report.counts["drift_fail"] == 1
    assert report.counts["disp_ratio_fail"] == 1
    assert report.counts["exceedance_count"] == 3  # period + drift + disp_ratio

    # 2. ETABS RC design table override
    etabs_rows = [
        {
            "UniqueName": "C1",
            "Story": "Story1",
            "Combo": "ULS_1.3D_1.5W",
            "As": 2100.0,
            "PMMRatio": 0.65,
            "ShearRatio": 0.40,
            "AxialRatio": 0.55,
        }
    ]
    report_etabs = run_code_checks(_make_rc_frame_model(), etabs_rc_rows=etabs_rows)
    assert report_etabs.overall_status == CheckStatus.PASS
    assert report_etabs.counts["rc_total"] == 1
    assert report_etabs.rc_checks[0].source == "etabs_gb50010"

    # 3. Steel member routing (mocked if gb50017 is not yet on disk, or real call if present)
    mat_s = gb_steel("Q355")
    sec_h = parse_section("H400x200x8x12", mat_s.id).model_copy(update={"id": "H400"})
    steel_model = _make_rc_frame_model().model_copy(
        update={
            "materials": [mat_s],
            "sections": [sec_h],
            "members": [
                m.model_copy(update={"section_id": "H400"})
                for m in _make_rc_frame_model().members
            ],
            "areas": [],
        }
    )

    if codes_pkg.check_all_steel_members is None:
        mock_steel = SteelMemberCheck(
            member_id="C1",
            role="column",
            section_id="H400",
            shape="i_section",
            material_grade="Q355",
            governing_case="ULS_1.3D_1.5W",
            length_m=3.6,
            k_eff=1.0,
            area_cm2=84.1,
            ix_cm=16.8,
            iy_cm=4.5,
            wx_cm3=1090.0,
            wy_cm3=160.0,
            n_kn=-500.0,
            v2_kn=50.0,
            v3_kn=0.0,
            m2_knm=0.0,
            m3_knm=80.0,
            f_design_mpa=305.0,
            fv_design_mpa=175.0,
            buckling_class="b",
            lambda_x=21.4,
            lambda_y=80.0,
            lambda_max=80.0,
            lambda_limit=150.0,
            slenderness_ratio=0.533,
            phi_x=0.96,
            phi_y=0.69,
            phi_min=0.69,
            strength_ratio=0.45,
            stability_ratio=0.55,
            governing_ratio=0.55,
            status=CheckStatus.PASS,
        )
        monkeypatch.setattr(codes_pkg, "check_all_steel_members", lambda m, cases=None: [mock_steel])

    steel_report = run_code_checks(steel_model)
    assert steel_report.structure_system == StructureSystem.STEEL_FRAME
    assert steel_report.counts["steel_total"] >= 1
    assert steel_report.counts["rc_total"] == 0
