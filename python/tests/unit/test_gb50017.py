"""Unit tests for GB 50017-2017 steel design code checks."""

from __future__ import annotations

import math

import pytest

from structai.codes.gb50017 import (
    check_all_steel_members,
    check_steel_member,
    compute_steel_section_props,
    gb50017_design_strength,
    gb50017_phi,
)
from structai.codes.models import CheckStatus
from structai.usm.schema import (
    LoadPattern,
    LocalAxes,
    Material,
    Member,
    MemberForceResult,
    Meta,
    Node,
    Section,
    UsmModel,
    UsmResults,
)

_DEFAULT_AXES = LocalAxes(
    e1=(0.0, 0.0, 1.0),
    e2=(1.0, 0.0, 0.0),
    e3=(0.0, 1.0, 0.0),
)


def _make_material(mat_id: str, grade: str, fy_mpa: float = 355.0) -> Material:
    return Material(
        id=mat_id,
        type="steel",
        grade=grade,
        e=2.06e8,
        nu=0.3,
        density=78.5,
        fy=fy_mpa * 1000.0,
    )


def _make_member(
    member_id: str,
    section_id: str,
    role: str = "column",
    i_node: str = "N1",
    j_node: str = "N2",
) -> Member:
    return Member(
        id=member_id,
        i_node=i_node,
        j_node=j_node,
        section_id=section_id,
        role=role,  # type: ignore[arg-type]
        local_axes=_DEFAULT_AXES,
    )


def test_gb50017_design_strength() -> None:
    assert gb50017_design_strength("Q235", 16.0) == (215.0, 125.0)
    assert gb50017_design_strength("Q235A", 20.0) == (205.0, 120.0)
    assert gb50017_design_strength("Q235B", 50.0) == (200.0, 115.0)

    assert gb50017_design_strength("Q355", 12.0) == (305.0, 175.0)
    assert gb50017_design_strength("q355b", 16.0) == (305.0, 175.0)
    assert gb50017_design_strength("Q355C", 25.0) == (295.0, 170.0)
    assert gb50017_design_strength("Q355", 50.0) == (290.0, 165.0)

    assert gb50017_design_strength("Q390D", 16.0) == (345.0, 200.0)
    assert gb50017_design_strength("Q390", 30.0) == (335.0, 195.0)

    assert gb50017_design_strength("Q420", 10.0) == (375.0, 215.0)
    assert gb50017_design_strength("Q420B", 40.0) == (360.0, 210.0)

    assert gb50017_design_strength("Q460", 16.0) == (410.0, 235.0)
    assert gb50017_design_strength("Q460C", 32.0) == (395.0, 225.0)

    with pytest.raises(ValueError):
        gb50017_design_strength("UNKNOWN", 16.0)


@pytest.mark.parametrize(
    ("section_class", "fy_mpa", "expected_by_lambda"),
    [
        ("a", 235.0, {20: 0.981, 60: 0.883, 100: 0.638, 140: 0.383}),
        ("b", 235.0, {20: 0.970, 60: 0.807, 100: 0.555, 140: 0.345}),
        ("c", 235.0, {20: 0.966, 60: 0.709, 100: 0.463, 140: 0.309}),
        ("a", 355.0, {20: 0.973, 60: 0.820, 100: 0.476, 140: 0.264}),
        ("b", 355.0, {20: 0.955, 60: 0.728, 100: 0.422, 140: 0.243}),
        ("c", 355.0, {20: 0.937, 60: 0.618, 100: 0.368, 140: 0.226}),
    ],
)
def test_gb50017_phi_table_d01(
    section_class: str,
    fy_mpa: float,
    expected_by_lambda: dict[int, float],
) -> None:
    for lam, expected in expected_by_lambda.items():
        actual = gb50017_phi(float(lam), fy_mpa=fy_mpa, section_class=section_class)  # type: ignore[arg-type]
        assert actual == pytest.approx(expected, abs=0.002)

    assert gb50017_phi(0.0, fy_mpa=fy_mpa, section_class=section_class) == 1.0  # type: ignore[arg-type]
    assert gb50017_phi(-5.0, fy_mpa=fy_mpa, section_class=section_class) == 1.0  # type: ignore[arg-type]
    assert 0.0 < gb50017_phi(120.0, fy_mpa=fy_mpa, section_class="d") < 1.0


def test_compute_steel_section_props() -> None:
    pipe = Section(id="P219x8", shape="pipe", dims={"od": 0.219, "tw": 0.008}, material_id="S1")
    p_props = compute_steel_section_props(pipe)
    expected_a_pipe = math.pi * 0.25 * (0.219**2 - 0.203**2)
    expected_i_pipe = math.pi / 64.0 * (0.219**4 - 0.203**4)
    assert p_props["A_m2"] == pytest.approx(expected_a_pipe, rel=1e-9)
    assert p_props["Ix_m4"] == pytest.approx(expected_i_pipe, rel=1e-9)
    assert p_props["Iy_m4"] == pytest.approx(expected_i_pipe, rel=1e-9)
    assert p_props["Wx_m3"] == pytest.approx(expected_i_pipe / 0.1095, rel=1e-9)
    assert p_props["Aw2_m2"] == pytest.approx(0.5 * expected_a_pipe, rel=1e-9)
    assert p_props["gamma_x"] == 1.15
    assert p_props["buckling_class"] == "a"
    assert p_props["max_t_mm"] == pytest.approx(8.0)

    h_sec = Section(
        id="HW300x300x10x15",
        shape="i_section",
        dims={"h": 0.300, "bf": 0.300, "tw": 0.010, "tf": 0.015},
        material_id="S1",
    )
    h_props = compute_steel_section_props(h_sec)
    assert h_props["gamma_x"] == 1.05
    assert h_props["gamma_y"] == 1.20
    assert h_props["Aw2_m2"] == pytest.approx(0.270 * 0.010, rel=1e-9)
    assert h_props["Aw3_m2"] == pytest.approx(2.0 * 0.300 * 0.015, rel=1e-9)
    assert h_props["buckling_class"] == "b"
    assert h_props["max_t_mm"] == pytest.approx(15.0)

    box_sec = Section(
        id="BOX400x400x16",
        shape="box",
        dims={"h": 0.400, "b": 0.400, "tw": 0.016, "tf": 0.016},
        material_id="S1",
    )
    b_props = compute_steel_section_props(box_sec)
    assert b_props["gamma_x"] == 1.05
    assert b_props["gamma_y"] == 1.05
    assert b_props["Aw2_m2"] == pytest.approx(2.0 * 0.368 * 0.016, rel=1e-9)
    assert b_props["buckling_class"] == "b"

    rect_sec = Section(id="R100x200", shape="rect", dims={"b": 0.100, "h": 0.200}, material_id="S1")
    r_props = compute_steel_section_props(rect_sec)
    assert r_props["A_m2"] == pytest.approx(0.02, rel=1e-9)
    assert r_props["Aw2_m2"] == pytest.approx((2.0 / 3.0) * 0.02, rel=1e-9)
    assert r_props["gamma_x"] == 1.20

    slab = Section(id="S150", shape="slab", dims={"thickness": 0.15}, material_id="S1")
    with pytest.raises(ValueError):
        compute_steel_section_props(slab)


def test_1_pipe_pure_tension_truss_pass() -> None:
    """Case 1: Pipe truss chord in pure tension -> PASS, lambda_limit=300."""
    mat = _make_material("S1", "Q355B", 355.0)
    sec = Section(id="P140x6", shape="pipe", dims={"od": 0.140, "tw": 0.006}, material_id="S1")
    n1 = Node(id="N1", xyz=(0.0, 0.0, 0.0))
    n2 = Node(id="N2", xyz=(4.0, 0.0, 0.0))
    mem = _make_member("M1", "P140x6", role="truss")

    p_kn = 450.0
    forces = {
        "COMB1": MemberForceResult(
            stations=[0.0, 4.0],
            p=[p_kn, p_kn],
            v2=[0.0, 0.0],
            v3=[0.0, 0.0],
            t=[0.0, 0.0],
            m2=[0.0, 0.0],
            m3=[0.0, 0.0],
        )
    }
    res = check_steel_member(mem, n1, n2, sec, mat, forces)

    a_m2 = math.pi * 0.25 * (0.140**2 - 0.128**2)
    i_m4 = math.pi / 64.0 * (0.140**4 - 0.128**4)
    ix_m = math.sqrt(i_m4 / a_m2)
    expected_strength = (p_kn * 1e-3 / a_m2) / 305.0
    expected_slend = (4.0 / ix_m) / 300.0

    assert res.buckling_class == "a"
    assert res.f_design_mpa == 305.0
    assert res.lambda_limit == 300.0
    assert res.stability_ratio == 0.0
    assert res.strength_ratio == pytest.approx(expected_strength, abs=1e-6)
    assert res.slenderness_ratio == pytest.approx(expected_slend, abs=1e-6)
    assert res.governing_ratio == pytest.approx(expected_strength, abs=1e-6)
    assert res.status == CheckStatus.PASS


def test_2_pipe_pure_compression_column_pass() -> None:
    """Case 2: Pipe column under pure axial compression -> PASS, class 'a' stability governs."""
    mat = _make_material("S1", "Q355", 355.0)
    sec = Section(id="P219x10", shape="pipe", dims={"od": 0.219, "tw": 0.010}, material_id="S1")
    n1 = Node(id="N1", xyz=(0.0, 0.0, 0.0))
    n2 = Node(id="N2", xyz=(0.0, 0.0, 4.5))
    mem = _make_member("M2", "P219x10", role="column")

    p_kn = -900.0
    forces = {
        "DL+LL": MemberForceResult(
            stations=[0.0, 4.5],
            p=[p_kn, p_kn],
            v2=[0.0, 0.0],
            v3=[0.0, 0.0],
            t=[0.0, 0.0],
            m2=[0.0, 0.0],
            m3=[0.0, 0.0],
        )
    }
    res = check_steel_member(mem, n1, n2, sec, mat, forces, k_eff_x=1.0, k_eff_y=1.0)

    a_m2 = math.pi * 0.25 * (0.219**2 - 0.199**2)
    i_m4 = math.pi / 64.0 * (0.219**4 - 0.199**4)
    ix_m = math.sqrt(i_m4 / a_m2)
    lam = 4.5 / ix_m
    phi = gb50017_phi(lam, fy_mpa=355.0, section_class="a")
    expected_stab = (abs(p_kn) * 1e-3) / (phi * a_m2 * 305.0)

    assert res.lambda_limit == 150.0
    assert res.phi_min == pytest.approx(phi, abs=1e-6)
    assert res.stability_ratio == pytest.approx(expected_stab, abs=1e-6)
    assert res.governing_ratio == pytest.approx(expected_stab, abs=1e-6)
    assert res.status == CheckStatus.PASS


def test_3_pipe_compression_bending_warn() -> None:
    """Case 3: Pipe column with compression + bending hitting WARN (0.90 < ratio <= 1.0)."""
    mat = _make_material("S1", "Q235B", 235.0)
    sec = Section(id="P219x8", shape="pipe", dims={"od": 0.219, "tw": 0.008}, material_id="S1")
    n1 = Node(id="N1", xyz=(0.0, 0.0, 0.0))
    n2 = Node(id="N2", xyz=(0.0, 0.0, 3.0))
    mem = _make_member("M3", "P219x8", role="column")

    # Hand-solve target for WARN (~0.95 stability_ratio)
    a_m2 = math.pi * 0.25 * (0.219**2 - 0.203**2)
    i_m4 = math.pi / 64.0 * (0.219**4 - 0.203**4)
    ix_m = math.sqrt(i_m4 / a_m2)
    wx_m3 = i_m4 / 0.1095
    lam = 3.0 / ix_m
    phi = gb50017_phi(lam, fy_mpa=235.0, section_class="a")
    n_ex_prime = (math.pi**2) * 206000.0 * 1000.0 * a_m2 / (1.1 * lam**2)

    p_kn = -500.0
    m3_knm = 30.0
    forces = {
        "COMB_W": MemberForceResult(
            stations=[0.0, 3.0],
            p=[p_kn, p_kn],
            v2=[10.0, 10.0],
            v3=[0.0, 0.0],
            t=[0.0, 0.0],
            m2=[0.0, 0.0],
            m3=[0.0, m3_knm],
        )
    }
    res = check_steel_member(mem, n1, n2, sec, mat, forces)

    expected_stab = (
        (500.0 * 1e-3) / (phi * a_m2 * 215.0)
        + (1.0 * 30.0 * 1e-3) / (1.15 * wx_m3 * (1.0 - 0.8 * 500.0 / n_ex_prime) * 215.0)
    )
    expected_strength = (500.0 * 1e-3 / a_m2 + 30.0 * 1e-3 / (1.15 * wx_m3)) / 215.0

    assert 0.90 < expected_stab <= 1.0
    assert res.stability_ratio == pytest.approx(expected_stab, abs=1e-6)
    assert res.strength_ratio == pytest.approx(expected_strength, abs=1e-6)
    assert res.governing_ratio == pytest.approx(expected_stab, abs=1e-6)
    assert res.status == CheckStatus.WARN


def test_4_pipe_slender_p76x5_tiny_force_slenderness_fail() -> None:
    """Case 4: Slender P76x5 brace with tiny axial compression -> FAIL by slenderness, not stress."""
    mat = _make_material("S1", "Q355", 355.0)
    sec = Section(id="P76x5", shape="pipe", dims={"od": 0.076, "tw": 0.005}, material_id="S1")
    n1 = Node(id="N1", xyz=(0.0, 0.0, 0.0))
    n2 = Node(id="N2", xyz=(5.0, 0.0, 0.0))
    mem = _make_member("M4", "P76x5", role="brace")

    p_kn = -5.0  # tiny compression
    forces = {
        "WIND": MemberForceResult(
            stations=[0.0, 5.0],
            p=[p_kn, p_kn],
            v2=[0.0, 0.0],
            v3=[0.0, 0.0],
            t=[0.0, 0.0],
            m2=[0.0, 0.0],
            m3=[0.0, 0.0],
        )
    }
    res = check_steel_member(mem, n1, n2, sec, mat, forces)

    a_m2 = math.pi * 0.25 * (0.076**2 - 0.066**2)
    i_m4 = math.pi / 64.0 * (0.076**4 - 0.066**4)
    ix_m = math.sqrt(i_m4 / a_m2)
    lam = 5.0 / ix_m
    phi = gb50017_phi(lam, fy_mpa=355.0, section_class="a")
    expected_stab = (5.0 * 1e-3) / (phi * a_m2 * 305.0)
    expected_slend = lam / 180.0

    assert expected_slend > 1.0
    assert expected_stab < 0.15
    assert res.lambda_limit == 180.0
    assert res.slenderness_ratio == pytest.approx(expected_slend, abs=1e-6)
    assert res.stability_ratio == pytest.approx(expected_stab, abs=1e-6)
    assert res.governing_ratio == pytest.approx(expected_slend, abs=1e-6)
    assert res.status == CheckStatus.FAIL


def test_5_i_section_beam_pure_bending_and_shear() -> None:
    """Case 5: Unbraced H-beam (N=0) with M3 + V2 -> verifies strength and Appendix C phi_bx."""
    mat = _make_material("S1", "Q355", 355.0)
    sec = Section(
        id="HN400x200x8x13",
        shape="i_section",
        dims={"h": 0.400, "bf": 0.200, "tw": 0.008, "tf": 0.013},
        material_id="S1",
    )
    n1 = Node(id="N1", xyz=(0.0, 0.0, 3.0))
    n2 = Node(id="N2", xyz=(6.0, 0.0, 3.0))
    mem = _make_member("B1", "HN400x200x8x13", role="beam")

    forces = {
        "DEAD": MemberForceResult(
            stations=[0.0, 3.0, 6.0],
            p=[0.0, 0.0, 0.0],
            v2=[120.0, 0.0, -120.0],
            v3=[0.0, 0.0, 0.0],
            t=[0.0, 0.0, 0.0],
            m2=[0.0, 0.0, 0.0],
            m3=[0.0, 180.0, 0.0],
        )
    }
    res = check_steel_member(mem, n1, n2, sec, mat, forces)

    props = compute_steel_section_props(sec)
    lambda_y = 6.0 / props["iy_m"]
    phi_b = (
        (4320.0 / (lambda_y**2))
        * (props["A_m2"] * 0.400 / props["Wx_m3"])
        * math.sqrt(1.0 + (lambda_y * 0.013 / (4.4 * 0.400)) ** 2)
        * (235.0 / 355.0)
    )
    phi_bx = min(1.0, 1.07 - 0.282 / phi_b) if phi_b > 0.6 else phi_b
    expected_sigma_mid = (180.0 * 1e-3 / (1.05 * props["Wx_m3"])) / 305.0
    expected_stab_mid = (180.0 * 1e-3) / (phi_bx * props["Wx_m3"] * 305.0)

    assert res.lambda_limit == 150.0
    assert res.strength_ratio == pytest.approx(expected_sigma_mid, abs=1e-6)
    assert res.stability_ratio == pytest.approx(expected_stab_mid, abs=1e-6)
    assert res.governing_ratio == pytest.approx(max(expected_sigma_mid, expected_stab_mid), abs=1e-6)
    assert res.status == CheckStatus.PASS


def test_6_i_section_column_uniaxial_compression_bending_fail() -> None:
    """Case 6: H-column with thick 22mm flange (f=295 MPa) under compression + M3 -> FAIL."""
    mat = _make_material("S1", "Q355", 355.0)
    sec = Section(
        id="HW350x350x12x22",
        shape="i_section",
        dims={"h": 0.350, "bf": 0.350, "tw": 0.012, "tf": 0.022},
        material_id="S1",
    )
    n1 = Node(id="N1", xyz=(0.0, 0.0, 0.0))
    n2 = Node(id="N2", xyz=(0.0, 0.0, 4.2))
    mem = _make_member("C1", "HW350x350x12x22", role="column")

    p_kn = -2600.0
    m3_knm = 380.0
    forces = {
        "SEIS": MemberForceResult(
            stations=[0.0, 4.2],
            p=[p_kn, p_kn],
            v2=[90.0, 90.0],
            v3=[0.0, 0.0],
            t=[0.0, 0.0],
            m2=[0.0, 0.0],
            m3=[m3_knm, -100.0],
        )
    }
    res = check_steel_member(mem, n1, n2, sec, mat, forces)

    props = compute_steel_section_props(sec)
    assert res.f_design_mpa == 295.0  # 16 < 22 <= 40
    assert res.fv_design_mpa == 170.0

    lam_x = 4.2 / props["ix_m"]
    lam_y = 4.2 / props["iy_m"]
    phi_x = gb50017_phi(lam_x, 355.0, "b")
    phi_y = gb50017_phi(lam_y, 355.0, "b")
    n_ex_prime = (math.pi**2) * 206000.0 * 1000.0 * props["A_m2"] / (1.1 * lam_x**2)

    phi_b = (
        (4320.0 / (lam_y**2))
        * (props["A_m2"] * 0.350 / props["Wx_m3"])
        * math.sqrt(1.0 + (lam_y * 0.022 / (4.4 * 0.350)) ** 2)
        * (235.0 / 355.0)
    )
    phi_bx = min(1.0, 1.07 - 0.282 / phi_b) if phi_b > 0.6 else phi_b

    stab_x = (
        (2600.0 * 1e-3) / (phi_x * props["A_m2"] * 295.0)
        + (1.0 * 380.0 * 1e-3)
        / (1.05 * props["Wx_m3"] * (1.0 - 0.8 * 2600.0 / n_ex_prime) * 295.0)
    )
    stab_y = (
        (2600.0 * 1e-3) / (phi_y * props["A_m2"] * 295.0)
        + (0.85 * 380.0 * 1e-3) / (phi_bx * props["Wx_m3"] * 295.0)
    )
    expected_stab = max(stab_x, stab_y)
    expected_strength = (
        2600.0 * 1e-3 / props["A_m2"] + 380.0 * 1e-3 / (1.05 * props["Wx_m3"])
    ) / 295.0

    assert res.m3_knm == 380.0
    assert res.strength_ratio == pytest.approx(expected_strength, abs=1e-6)
    assert res.stability_ratio == pytest.approx(expected_stab, abs=1e-6)
    assert res.governing_ratio == pytest.approx(expected_stab, abs=1e-6)
    assert res.status == CheckStatus.FAIL


def test_7_i_section_column_biaxial_compression_bending_and_shear() -> None:
    """Case 7: H-column under biaxial bending + compression + biaxial shear across two cases."""
    mat = _make_material("S1", "Q420B", 420.0)
    sec = Section(
        id="H300x250x10x16",
        shape="i_section",
        dims={"h": 0.300, "bf": 0.250, "tw": 0.010, "tf": 0.016},
        material_id="S1",
    )
    n1 = Node(id="N1", xyz=(0.0, 0.0, 0.0))
    n2 = Node(id="N2", xyz=(0.0, 0.0, 3.6))
    mem = _make_member("C2", "H300x250x10x16", role="column")

    forces = {
        "CASE_A": MemberForceResult(
            stations=[0.0, 3.6],
            p=[-600.0, -600.0],
            v2=[40.0, 40.0],
            v3=[15.0, 15.0],
            t=[0.0, 0.0],
            m2=[20.0, -10.0],
            m3=[80.0, -40.0],
        ),
        "CASE_B": MemberForceResult(
            stations=[0.0, 3.6],
            p=[-1200.0, -1200.0],
            v2=[180.0, 180.0],
            v3=[50.0, 50.0],
            t=[0.0, 0.0],
            m2=[65.0, -30.0],
            m3=[150.0, -90.0],
        ),
    }
    res = check_steel_member(mem, n1, n2, sec, mat, forces, k_eff_x=1.0, k_eff_y=0.8)

    props = compute_steel_section_props(sec)
    lam_x = 1.0 * 3.6 / props["ix_m"]
    lam_y = 0.8 * 3.6 / props["iy_m"]
    phi_x = gb50017_phi(lam_x, 420.0, "b")
    phi_y = gb50017_phi(lam_y, 420.0, "b")
    n_ex_prime = (math.pi**2) * 206000.0 * 1000.0 * props["A_m2"] / (1.1 * lam_x**2)
    n_ey_prime = (math.pi**2) * 206000.0 * 1000.0 * props["A_m2"] / (1.1 * lam_y**2)

    phi_b = (
        (4320.0 / (lam_y**2))
        * (props["A_m2"] * 0.300 / props["Wx_m3"])
        * math.sqrt(1.0 + (lam_y * 0.016 / (4.4 * 0.300)) ** 2)
        * (235.0 / 420.0)
    )
    phi_bx = min(1.0, 1.07 - 0.282 / phi_b) if phi_b > 0.6 else phi_b

    f_mpa, fv_mpa = 375.0, 215.0
    sigma_ratio = (
        1200.0 * 1e-3 / props["A_m2"]
        + 150.0 * 1e-3 / (1.05 * props["Wx_m3"])
        + 65.0 * 1e-3 / (1.20 * props["Wy_m3"])
    ) / f_mpa
    tau_ratio = max(180.0 * 1e-3 / props["Aw2_m2"], 50.0 * 1e-3 / props["Aw3_m2"]) / fv_mpa
    expected_strength = max(sigma_ratio, tau_ratio)

    stab_x = (
        (1200.0 * 1e-3) / (phi_x * props["A_m2"] * f_mpa)
        + (1.0 * 150.0 * 1e-3)
        / (1.05 * props["Wx_m3"] * (1.0 - 0.8 * 1200.0 / n_ex_prime) * f_mpa)
        + 1.0 * (0.85 * 65.0 * 1e-3) / (1.0 * props["Wy_m3"] * f_mpa)
    )
    stab_y = (
        (1200.0 * 1e-3) / (phi_y * props["A_m2"] * f_mpa)
        + 1.0 * (0.85 * 150.0 * 1e-3) / (phi_bx * props["Wx_m3"] * f_mpa)
        + (1.0 * 65.0 * 1e-3)
        / (1.20 * props["Wy_m3"] * (1.0 - 0.8 * 1200.0 / n_ey_prime) * f_mpa)
    )
    expected_stab = max(stab_x, stab_y)

    assert res.governing_case == "CASE_B"
    assert res.f_design_mpa == 375.0
    assert res.strength_ratio == pytest.approx(expected_strength, abs=1e-6)
    assert res.stability_ratio == pytest.approx(expected_stab, abs=1e-6)


def test_8_box_column_axial_and_shear() -> None:
    """Case 8: Box column under compression + high shear -> shear-controlled strength vs stability."""
    mat = _make_material("S1", "Q355", 355.0)
    sec = Section(
        id="BOX300x300x12",
        shape="box",
        dims={"h": 0.300, "b": 0.300, "tw": 0.012, "tf": 0.012},
        material_id="S1",
    )
    n1 = Node(id="N1", xyz=(0.0, 0.0, 0.0))
    n2 = Node(id="N2", xyz=(0.0, 0.0, 3.0))
    mem = _make_member("C3", "BOX300x300x12", role="column")

    p_kn = -800.0
    v2_kn = 950.0
    forces = {
        "SHEAR_CASE": MemberForceResult(
            stations=[0.0, 3.0],
            p=[p_kn, p_kn],
            v2=[v2_kn, v2_kn],
            v3=[0.0, 0.0],
            t=[0.0, 0.0],
            m2=[0.0, 0.0],
            m3=[0.0, 0.0],
        )
    }
    res = check_steel_member(mem, n1, n2, sec, mat, forces)

    props = compute_steel_section_props(sec)
    lam = 3.0 / props["ix_m"]
    phi = gb50017_phi(lam, 355.0, "b")
    expected_tau = (v2_kn * 1e-3 / props["Aw2_m2"]) / 175.0
    expected_stab = (800.0 * 1e-3) / (phi * props["A_m2"] * 305.0)

    assert res.strength_ratio == pytest.approx(expected_tau, abs=1e-6)
    assert res.stability_ratio == pytest.approx(expected_stab, abs=1e-6)
    assert res.governing_ratio == pytest.approx(max(expected_tau, expected_stab), abs=1e-6)
    assert res.status == CheckStatus.PASS


def test_9_box_column_biaxial_compression_bending_eta_07() -> None:
    """Case 9: Box column biaxial compression + bending verifying closed-section eta=0.7."""
    mat = _make_material("S1", "Q390B", 390.0)
    sec = Section(
        id="BOX400x300x16x20",
        shape="box",
        dims={"h": 0.400, "b": 0.300, "tw": 0.016, "tf": 0.020},
        material_id="S1",
    )
    n1 = Node(id="N1", xyz=(0.0, 0.0, 0.0))
    n2 = Node(id="N2", xyz=(0.0, 0.0, 6.5))
    mem = _make_member("C4", "BOX400x300x16x20", role="column")

    p_kn = -2400.0
    m3_knm = 320.0
    m2_knm = 180.0
    forces = {
        "G_COMB": MemberForceResult(
            stations=[0.0, 6.5],
            p=[p_kn, p_kn],
            v2=[80.0, 80.0],
            v3=[45.0, 45.0],
            t=[0.0, 0.0],
            m2=[m2_knm, 0.0],
            m3=[m3_knm, 0.0],
        )
    }
    res = check_steel_member(mem, n1, n2, sec, mat, forces)

    props = compute_steel_section_props(sec)
    assert res.f_design_mpa == 335.0  # Q390, max_t = 20mm -> (335, 195)
    assert res.fv_design_mpa == 195.0

    lam_x = 6.5 / props["ix_m"]
    lam_y = 6.5 / props["iy_m"]
    phi_x = gb50017_phi(lam_x, 390.0, "b")
    phi_y = gb50017_phi(lam_y, 390.0, "b")
    n_ex_prime = (math.pi**2) * 206000.0 * 1000.0 * props["A_m2"] / (1.1 * lam_x**2)
    n_ey_prime = (math.pi**2) * 206000.0 * 1000.0 * props["A_m2"] / (1.1 * lam_y**2)

    stab_x = (
        (2400.0 * 1e-3) / (phi_x * props["A_m2"] * 335.0)
        + (1.0 * 320.0 * 1e-3)
        / (1.05 * props["Wx_m3"] * (1.0 - 0.8 * 2400.0 / n_ex_prime) * 335.0)
        + 0.7 * (0.85 * 180.0 * 1e-3) / (props["Wy_m3"] * 335.0)
    )
    stab_y = (
        (2400.0 * 1e-3) / (phi_y * props["A_m2"] * 335.0)
        + 0.7 * (0.85 * 320.0 * 1e-3) / (props["Wx_m3"] * 335.0)
        + (1.0 * 180.0 * 1e-3)
        / (1.05 * props["Wy_m3"] * (1.0 - 0.8 * 2400.0 / n_ey_prime) * 335.0)
    )
    expected_stab = max(stab_x, stab_y)

    assert res.stability_ratio == pytest.approx(expected_stab, abs=1e-6)
    assert res.governing_ratio == pytest.approx(expected_stab, abs=1e-6)


def test_10_box_brace_compression_vs_tension_slenderness() -> None:
    """Case 10: Diagonal box brace verifying lambda_limit=180 when ever compressed."""
    mat = _make_material("S1", "Q355", 355.0)
    sec = Section(
        id="BOX150x150x8",
        shape="box",
        dims={"h": 0.150, "b": 0.150, "tw": 0.008, "tf": 0.008},
        material_id="S1",
    )
    n1 = Node(id="N1", xyz=(0.0, 0.0, 0.0))
    n2 = Node(id="N2", xyz=(6.0, 0.0, 4.5))  # length = 7.5 m
    mem = _make_member("BR1", "BOX150x150x8", role="brace")

    # Case 1 is tension, Case 2 is compression -> member is ever in compression (limit=180)
    forces = {
        "SEIS_POS": MemberForceResult(
            stations=[0.0, 7.5],
            p=[400.0, 400.0],
            v2=[0.0, 0.0],
            v3=[0.0, 0.0],
            t=[0.0, 0.0],
            m2=[0.0, 0.0],
            m3=[0.0, 0.0],
        ),
        "SEIS_NEG": MemberForceResult(
            stations=[0.0, 7.5],
            p=[-250.0, -250.0],
            v2=[0.0, 0.0],
            v3=[0.0, 0.0],
            t=[0.0, 0.0],
            m2=[0.0, 0.0],
            m3=[0.0, 0.0],
        ),
    }
    res = check_steel_member(mem, n1, n2, sec, mat, forces)

    props = compute_steel_section_props(sec)
    lam = 7.5 / props["ix_m"]
    phi = gb50017_phi(lam, 355.0, "b")
    expected_stab = (250.0 * 1e-3) / (phi * props["A_m2"] * 305.0)

    assert res.length_m == pytest.approx(7.5, abs=1e-9)
    assert res.lambda_limit == 180.0
    assert res.slenderness_ratio == pytest.approx(lam / 180.0, abs=1e-6)
    assert res.stability_ratio == pytest.approx(expected_stab, abs=1e-6)
    assert res.governing_case == "SEIS_NEG"


def test_check_all_steel_members_filters_and_runs() -> None:
    """Verify check_all_steel_members filters concrete members and honors cases & k_eff_by_role."""
    model = UsmModel(
        meta=Meta(project="MixedFrame"),
        materials=[
            _make_material("S355", "Q355", 355.0),
            Material(
                id="C40", type="concrete", grade="C40", e=3.25e7, nu=0.2, density=25.0, fc=19100.0
            ),
        ],
        sections=[
            Section(id="P219x8", shape="pipe", dims={"od": 0.219, "tw": 0.008}, material_id="S355"),
            Section(id="RC500x500", shape="rect", dims={"b": 0.5, "h": 0.5}, material_id="C40"),
        ],
        nodes=[
            Node(id="N1", xyz=(0.0, 0.0, 0.0)),
            Node(id="N2", xyz=(0.0, 0.0, 4.0)),
            Node(id="N3", xyz=(5.0, 0.0, 4.0)),
        ],
        members=[
            _make_member("ST1", "P219x8", role="column", i_node="N1", j_node="N2"),
            _make_member("RC1", "RC500x500", role="beam", i_node="N2", j_node="N3"),
        ],
        load_patterns=[LoadPattern(id="DL", type="dead", self_weight_factor=1.0)],
        results=UsmResults(
            member_forces={
                "DL": {
                    "ST1": MemberForceResult(
                        stations=[0.0, 4.0],
                        p=[-500.0, -500.0],
                        v2=[0.0, 0.0],
                        v3=[0.0, 0.0],
                        t=[0.0, 0.0],
                        m2=[0.0, 0.0],
                        m3=[0.0, 0.0],
                    ),
                    "RC1": MemberForceResult(
                        stations=[0.0, 5.0],
                        p=[-100.0, -100.0],
                        v2=[50.0, -50.0],
                        v3=[0.0, 0.0],
                        t=[0.0, 0.0],
                        m2=[0.0, 0.0],
                        m3=[100.0, 100.0],
                    ),
                }
            }
        ),
    )

    checks = check_all_steel_members(model, cases=["DL"], k_eff_by_role={"column": 1.2})
    assert len(checks) == 1
    assert checks[0].member_id == "ST1"
    assert checks[0].k_eff == 1.2
    assert checks[0].governing_case == "DL"
    assert checks[0].status == CheckStatus.PASS
