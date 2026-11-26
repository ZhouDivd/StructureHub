"""Tests for long-span / industrial ETABS capabilities: tapered beams, P-Delta, buckling, and native design results."""

from __future__ import annotations

import numpy as np
import pytest

from structai.usm import (
    AnalysisOptions,
    BucklingResult,
    Combination,
    ConcreteDesignResult,
    LoadPattern,
    Member,
    MemberForceResult,
    Meta,
    Node,
    Section,
    SteelDesignResult,
    UsmModel,
    UsmResults,
    compute_csi_axes,
    gb_concrete,
    gb_steel,
    parse_section,
    section_area_m2,
    section_inertias_m4,
    validate_usm,
)
from structai.viewer.diagrams import compute_member_utilization, compute_rc_member_rebar_cm2
from structai.viewer.scene import build_extruded_members_mesh


def test_parse_tapered_sections_and_properties() -> None:
    sec_h = parse_section("TH500-900x250x10x16", "Q355")
    assert sec_h.shape == "tapered"
    assert sec_h.dims["h_i"] == pytest.approx(0.5)
    assert sec_h.dims["h_j"] == pytest.approx(0.9)
    assert sec_h.dims["bf"] == pytest.approx(0.25)
    assert sec_h.dims["tw"] == pytest.approx(0.01)
    assert sec_h.dims["tf"] == pytest.approx(0.016)
    assert sec_h.dims["ei33_var"] == pytest.approx(3.0)

    # Mid-span h_mid = 0.70m -> compare area & inertia against prismatic H700x250x10x16
    mid_h = parse_section("H700x250x10x16", "Q355")
    assert section_area_m2(sec_h) == pytest.approx(section_area_m2(mid_h))
    i3_t, i2_t = section_inertias_m4(sec_h)
    i3_m, i2_m = section_inertias_m4(mid_h)
    assert i3_t == pytest.approx(i3_m)
    assert i2_t == pytest.approx(i2_m)

    # Also support tilde syntax H500~900x250x10x16 and tapered rectangular beam TB300x500-800
    sec_tilde = parse_section("H500~900x250x10x16", "Q355")
    assert sec_tilde.shape == "tapered"
    assert sec_tilde.dims["h_j"] == pytest.approx(0.9)

    sec_rect = parse_section("TB300x500-800", "C30")
    assert sec_rect.shape == "tapered"
    assert sec_rect.dims["b"] == pytest.approx(0.3)
    assert sec_rect.dims["h_i"] == pytest.approx(0.5)
    assert sec_rect.dims["h_j"] == pytest.approx(0.8)
    assert section_area_m2(sec_rect) == pytest.approx(0.3 * 0.65)


def test_usm_schema_validates_tapered_pdelta_buckling_and_design_results() -> None:
    steel = gb_steel("Q355")
    conc = gb_concrete("C30")
    tapered_rafter = parse_section("TH400-900x250x10x16", steel.id)
    rc_col = parse_section("COL_500x500", conc.id)
    rc_beam = parse_section("BEAM_300x600", conc.id)

    n1 = Node(id="N1", xyz=(0.0, 0.0, 0.0), restraint=(True, True, True, True, True, True))
    n2 = Node(id="N2", xyz=(0.0, 0.0, 6.0))
    n3 = Node(id="N3", xyz=(12.0, 0.0, 6.0))

    m_col = Member(
        id="C1",
        i_node="N1",
        j_node="N2",
        section_id=rc_col.id,
        role="column",
        local_axes=compute_csi_axes(n1.xyz, n2.xyz),
    )
    m_rafter = Member(
        id="B1",
        i_node="N2",
        j_node="N3",
        section_id=tapered_rafter.id,
        role="beam",
        local_axes=compute_csi_axes(n2.xyz, n3.xyz),
    )
    m_rc_beam = Member(
        id="B2",
        i_node="N2",
        j_node="N3",
        section_id=rc_beam.id,
        role="beam",
        local_axes=compute_csi_axes(n2.xyz, n3.xyz),
    )

    model = UsmModel(
        meta=Meta(project="portal_frame_advanced"),
        materials=[steel, conc],
        sections=[tapered_rafter, rc_col, rc_beam],
        nodes=[n1, n2, n3],
        members=[m_col, m_rafter, m_rc_beam],
        load_patterns=[
            LoadPattern(id="DEAD", type="dead", self_weight_factor=1.0),
            LoadPattern(id="LIVE", type="live", self_weight_factor=0.0),
        ],
        combinations=[Combination(id="ULS", factors={"DEAD": 1.3, "LIVE": 1.5})],
        analysis_options=AnalysisOptions(
            p_delta=True,
            p_delta_factors={"DEAD": 1.2, "LIVE": 0.5},
            buckling=True,
            buckling_modes=4,
            buckling_factors={"DEAD": 1.0, "LIVE": 1.0},
            run_steel_design=True,
            steel_design_code="Chinese 2018",
            run_concrete_design=True,
            concrete_design_code="Chinese 2010",
        ),
        results=UsmResults(
            buckling=[
                BucklingResult(case_name="BUCKLING", mode=1, factor=6.42),
                BucklingResult(case_name="BUCKLING", mode=2, factor=9.15),
            ],
            steel_design={
                "B1": SteelDesignResult(
                    design_section=tapered_rafter.id,
                    status="No Messages",
                    pmm_combo="ULS",
                    pmm_ratio=0.785,
                    p_ratio=0.12,
                    m_maj_ratio=0.665,
                    v_maj_ratio=0.24,
                )
            },
            concrete_design={
                "C1": ConcreteDesignResult(
                    role="column",
                    governing_combo="ULS",
                    as_col_cm2=32.5,
                    pmm_ratio=0.62,
                    av_maj_cm2_per_m=6.8,
                ),
                "B2": ConcreteDesignResult(
                    role="beam",
                    governing_combo="ULS",
                    as_top_cm2=14.2,
                    as_bot_cm2=9.8,
                    av_maj_cm2_per_m=4.5,
                ),
            },
            member_forces={
                "ULS": {
                    "B1": MemberForceResult(
                        stations=[0.0, 6.0, 12.0],
                        p=[-10.0, -10.0, -10.0],
                        v2=[5.0, 0.0, -5.0],
                        v3=[0.0, 0.0, 0.0],
                        t=[0.0, 0.0, 0.0],
                        m2=[0.0, 0.0, 0.0],
                        m3=[-5.0, 10.0, -5.0],
                    ),
                    "C1": MemberForceResult(
                        stations=[0.0, 6.0],
                        p=[-500.0, -500.0],
                        v2=[10.0, 10.0],
                        v3=[0.0, 0.0],
                        t=[0.0, 0.0],
                        m2=[20.0, -20.0],
                        m3=[80.0, -80.0],
                    ),
                    "B2": MemberForceResult(
                        stations=[0.0, 6.0, 12.0],
                        p=[0.0, 0.0, 0.0],
                        v2=[10.0, 0.0, -10.0],
                        v3=[0.0, 0.0, 0.0],
                        t=[0.0, 0.0, 0.0],
                        m2=[0.0, 0.0, 0.0],
                        m3=[-10.0, 20.0, -10.0],
                    ),
                }
            },
        ),
    )

    errs = validate_usm(model)
    assert errs == []

    # VTK utilization prefers ETABS native steel design PMM ratio (0.785) over tiny elastic force ratio
    dc_b1 = compute_member_utilization(model, m_rafter, "ULS")
    assert dc_b1 == pytest.approx(0.785)

    # VTK RC rebar prefers ETABS native concrete design rebar areas
    rc_b2_info = compute_rc_member_rebar_cm2(model, m_rc_beam, "ULS")
    assert rc_b2_info is not None
    assert rc_b2_info["source"] == "etabs_design"
    assert rc_b2_info["as_top_cm2"] == pytest.approx(14.2)
    assert rc_b2_info["as_bot_cm2"] == pytest.approx(9.8)

    rc_c1_info = compute_rc_member_rebar_cm2(model, m_col, "ULS")
    assert rc_c1_info is not None
    assert rc_c1_info["source"] == "etabs_design"
    assert rc_c1_info["as_cm2"] == pytest.approx(32.5)
    assert rc_c1_info["pmm_ratio"] == pytest.approx(0.62)


def test_tapered_member_extrudes_with_varying_end_depths() -> None:
    n1 = Node(id="N1", xyz=(0.0, 0.0, 0.0))
    n2 = Node(id="N2", xyz=(10.0, 0.0, 0.0))
    sec = Section(
        id="TAPER_1",
        shape="tapered",
        dims={"h_i": 0.4, "h_j": 0.9, "bf": 0.25, "tw": 0.01, "tf": 0.016},
        material_id="Q355",
    )
    mem = Member(
        id="M1",
        i_node="N1",
        j_node="N2",
        section_id=sec.id,
        role="beam",
        local_axes=compute_csi_axes(n1.xyz, n2.xyz),
    )

    mesh = build_extruded_members_mesh([mem], {"N1": n1, "N2": n2}, {sec.id: sec})
    assert mesh is not None
    pts = np.asarray(mesh.points, dtype=np.float64)
    assert pts.shape == (8, 3)

    # First 4 vertices are at x=0 (i-end, depth h_i=0.4 along Z), last 4 at x=10 (j-end, depth h_j=0.9 along Z)
    z_span_i = float(np.max(pts[:4, 2]) - np.min(pts[:4, 2]))
    z_span_j = float(np.max(pts[4:, 2]) - np.min(pts[4:, 2]))
    assert z_span_i == pytest.approx(0.4, abs=1e-5)
    assert z_span_j == pytest.approx(0.9, abs=1e-5)


def test_seismic_temp_combos_and_governing_utilization() -> None:
    from structai.usm import Loads, TemperatureLoad, generate_gb50009_combos
    from structai.viewer.state import GOVERNING_CASE_KEY, resolve_default_case

    combos = generate_gb50009_combos(
        wind_id="WIND_X",
        wind_y_id="WIND_Y",
        seismic_x_id="EQX",
        seismic_y_id="EQY",
        temp_id="TEMP",
    )
    combo_ids = {c.id for c in combos}
    assert "ULS_1.3G_1.4EQX" in combo_ids
    assert "ULS_1.3G_1.4EQY_NEG" in combo_ids
    assert "ULS_1.3D_1.5L_0.9Tpos" in combo_ids
    assert "ULS_1.3D_1.05L_1.5Tneg" in combo_ids
    eqx_combo = next(c for c in combos if c.id == "ULS_1.3G_1.4EQX")
    assert eqx_combo.factors["DEAD"] == pytest.approx(1.3)
    assert eqx_combo.factors["LIVE"] == pytest.approx(0.65)
    assert eqx_combo.factors["EQX"] == pytest.approx(1.4)

    steel = gb_steel("Q355")
    sec = parse_section("H400x200x8x12", steel.id)
    n1 = Node(id="N1", xyz=(0.0, 0.0, 0.0), restraint=(True, True, True, True, True, True))
    n2 = Node(id="N2", xyz=(6.0, 0.0, 0.0), restraint=(True, True, True, True, True, True))
    mem = Member(id="B1", i_node="N1", j_node="N2", section_id=sec.id, role="beam", local_axes=compute_csi_axes(n1.xyz, n2.xyz))

    model = UsmModel(
        meta=Meta(project="seismic_temp_env"),
        materials=[steel],
        sections=[sec],
        nodes=[n1, n2],
        members=[mem],
        load_patterns=[
            LoadPattern(id="DEAD", type="dead", self_weight_factor=1.0),
            LoadPattern(id="LIVE", type="live", self_weight_factor=0.0),
            LoadPattern(id="WIND_X", type="wind", self_weight_factor=0.0),
            LoadPattern(id="EQX", type="seismic", self_weight_factor=0.0),
            LoadPattern(id="TEMP", type="temperature", self_weight_factor=0.0),
        ],
        loads=Loads(
            temperature=[
                TemperatureLoad(target_type="member", target_id="B1", pattern="TEMP", delta_t_c=30.0)
            ]
        ),
        combinations=[
            Combination(id="ULS_1.3D_1.5L", factors={"DEAD": 1.3, "LIVE": 1.5}),
            Combination(id="ULS_1.3G_1.4EQX", factors={"DEAD": 1.3, "LIVE": 0.65, "EQX": 1.4}),
        ],
        results=UsmResults(
            member_forces={
                "WIND_X": {
                    "B1": MemberForceResult(
                        stations=[0.0, 6.0], p=[-10.0, -10.0], v2=[2.0, -2.0],
                        v3=[0.0, 0.0], t=[0.0, 0.0], m2=[0.0, 0.0], m3=[20.0, -20.0],
                    )
                },
                "ULS_1.3D_1.5L": {
                    "B1": MemberForceResult(
                        stations=[0.0, 6.0], p=[-20.0, -20.0], v2=[5.0, -5.0],
                        v3=[0.0, 0.0], t=[0.0, 0.0], m2=[0.0, 0.0], m3=[80.0, -80.0],
                    )
                },
                "ULS_1.3G_1.4EQX": {
                    "B1": MemberForceResult(
                        stations=[0.0, 6.0], p=[-300.0, -300.0], v2=[10.0, -10.0],
                        v3=[0.0, 0.0], t=[0.0, 0.0], m2=[0.0, 0.0], m3=[200.0, -200.0],
                    )
                },
            }
        ),
    )
    assert validate_usm(model) == []
    # Default case must NOT pick WIND_X when ULS combinations exist
    assert resolve_default_case(model) != "WIND_X"
    # Governing envelope D/C picks max across combinations (ULS_1.3G_1.4EQX > ULS_1.3D_1.5L > WIND_X)
    dc_wind = compute_member_utilization(model, mem, "WIND_X")
    dc_eq = compute_member_utilization(model, mem, "ULS_1.3G_1.4EQX")
    dc_gov = compute_member_utilization(model, mem, GOVERNING_CASE_KEY)
    assert dc_gov == pytest.approx(dc_eq)
    assert dc_gov > dc_wind

