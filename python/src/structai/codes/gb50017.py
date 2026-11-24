"""GB 50017-2017 Standard for Design of Steel Structures member verification.

All USM inputs use SI ``kN-m-C`` units:
- Forces: ``kN`` (``P > 0`` tension, ``P < 0`` compression)
- Moments: ``kN*m``
- Lengths / section dimensions: ``m``
- Material modulus / yield stress: ``kPa``
"""

from __future__ import annotations

import math
import re
from typing import Any, Literal

from structai.codes.models import CheckStatus, SteelMemberCheck
from structai.usm.schema import Material, Member, MemberForceResult, Node, Section, UsmModel
from structai.usm.sections import section_area_m2, section_inertias_m4

# GB 50017-2017 Table 4.4.1 design strengths: list of (max_thickness_mm, f_mpa, fv_mpa)
_TABLE_4_4_1: dict[str, list[tuple[float, float, float]]] = {
    "Q235": [
        (16.0, 215.0, 125.0),
        (40.0, 205.0, 120.0),
        (60.0, 200.0, 115.0),
        (math.inf, 190.0, 110.0),
    ],
    "Q355": [
        (16.0, 305.0, 175.0),
        (40.0, 295.0, 170.0),
        (63.0, 290.0, 165.0),
        (80.0, 280.0, 160.0),
        (math.inf, 270.0, 155.0),
    ],
    "Q390": [
        (16.0, 345.0, 200.0),
        (40.0, 335.0, 195.0),
        (63.0, 325.0, 190.0),
        (80.0, 315.0, 180.0),
        (math.inf, 305.0, 175.0),
    ],
    "Q420": [
        (16.0, 375.0, 215.0),
        (40.0, 360.0, 210.0),
        (63.0, 350.0, 205.0),
        (80.0, 340.0, 195.0),
        (math.inf, 330.0, 190.0),
    ],
    "Q460": [
        (16.0, 410.0, 235.0),
        (40.0, 395.0, 225.0),
        (63.0, 380.0, 220.0),
        (80.0, 365.0, 210.0),
        (math.inf, 355.0, 205.0),
    ],
}

_NOMINAL_FY_MPA: dict[str, float] = {
    "Q235": 235.0,
    "Q345": 345.0,
    "Q355": 355.0,
    "Q390": 390.0,
    "Q420": 420.0,
    "Q460": 460.0,
}

_GRADE_RE = re.compile(r"Q\s*(235|345|355|390|420|460)", re.IGNORECASE)


def _normalize_grade(grade: str) -> str:
    """Normalize grade string such as ``'Q355B'`` or ``'q235-a'`` to canonical grade key."""
    if not grade or not grade.strip():
        raise ValueError(f"Unsupported GB 50017 steel grade: '{grade}'.")
    match = _GRADE_RE.search(grade.strip())
    if not match:
        raise ValueError(f"Unsupported GB 50017 steel grade: '{grade}'.")
    return f"Q{match.group(1)}"


def gb50017_design_strength(grade: str, thickness_mm: float = 16.0) -> tuple[float, float]:
    """Return ``(f_mpa, fv_mpa)`` per GB 50017-2017 Table 4.4.1.

    Parameters
    ----------
    grade:
        Steel grade string (e.g., ``"Q235"``, ``"Q355B"``, ``"Q420C"``).
    thickness_mm:
        Controlling plate or wall thickness in mm.
    """
    norm = _normalize_grade(grade)
    table_key = "Q355" if norm == "Q345" else norm
    t_eff = max(0.0, float(thickness_mm))
    for max_t, f_mpa, fv_mpa in _TABLE_4_4_1[table_key]:
        if t_eff <= max_t:
            return f_mpa, fv_mpa
    _, f_mpa, fv_mpa = _TABLE_4_4_1[table_key][-1]
    return f_mpa, fv_mpa


def gb50017_phi(
    slenderness: float,
    fy_mpa: float = 355.0,
    section_class: Literal["a", "b", "c", "d"] = "b",
) -> float:
    """Compute axial compression stability factor ``phi`` per GB 50017-2017 Appendix D."""
    if slenderness <= 0.0:
        return 1.0
    if fy_mpa <= 0.0:
        raise ValueError(f"fy_mpa must be positive, got {fy_mpa}.")

    eps_k = math.sqrt(235.0 / fy_mpa)
    lambda_n = (slenderness / (math.pi * eps_k)) * math.sqrt(235.0 / 206000.0)

    cls = section_class.lower()
    if cls == "a":
        alpha_1, alpha_2, alpha_3 = 0.41, 0.986, 0.152
    elif cls == "b":
        alpha_1, alpha_2, alpha_3 = 0.65, 0.965, 0.300
    elif cls == "c":
        if lambda_n <= 1.05:
            alpha_1, alpha_2, alpha_3 = 0.73, 0.906, 0.595
        else:
            alpha_1, alpha_2, alpha_3 = 0.73, 1.216, 0.302
    elif cls == "d":
        if lambda_n <= 1.05:
            alpha_1, alpha_2, alpha_3 = 1.35, 0.868, 0.915
        else:
            alpha_1, alpha_2, alpha_3 = 1.35, 1.375, 0.432
    else:
        raise ValueError(f"Invalid buckling class '{section_class}'; expected 'a', 'b', 'c', or 'd'.")

    if lambda_n <= 0.215:
        phi = 1.0 - alpha_1 * (lambda_n**2)
    else:
        b_term = alpha_2 + alpha_3 * lambda_n + lambda_n**2
        disc = max(0.0, b_term**2 - 4.0 * (lambda_n**2))
        phi = (b_term - math.sqrt(disc)) / (2.0 * (lambda_n**2))

    return max(0.0, min(1.0, phi))


def compute_steel_section_props(section: Section) -> dict[str, Any]:
    """Compute GB 50017 geometric and plastic adaptation properties for a steel ``Section``."""
    shape = section.shape.strip().lower()
    dims = section.dims
    if shape not in ("pipe", "i_section", "box", "rect"):
        raise ValueError(f"Unsupported steel section shape '{section.shape}'.")

    area_m2 = section_area_m2(section)
    i3_m4, i2_m4 = section_inertias_m4(section)
    ix_m = math.sqrt(i3_m4 / area_m2) if area_m2 > 0.0 else 0.0
    iy_m = math.sqrt(i2_m4 / area_m2) if area_m2 > 0.0 else 0.0

    if shape == "pipe":
        od = float(dims.get("od", dims.get("d", 0.0)))
        tw = float(dims.get("tw", dims.get("t", 0.0)))
        wx_m3 = i3_m4 / (od * 0.5) if od > 0.0 else 0.0
        wy_m3 = i2_m4 / (od * 0.5) if od > 0.0 else 0.0
        aw2_m2 = 0.5 * area_m2
        aw3_m2 = 0.5 * area_m2
        gamma_x = 1.15
        gamma_y = 1.15
        max_t_mm = tw * 1000.0
        buckling_class: Literal["a", "b", "c", "d"] = "a"
    elif shape == "i_section":
        h = float(dims.get("h", 0.0))
        bf = float(dims.get("bf", 0.0))
        tw = float(dims.get("tw", 0.0))
        tf = float(dims.get("tf", 0.0))
        bfb = float(dims.get("bfb", bf))
        tfb = float(dims.get("tfb", tf))
        h_w = max(0.0, h - tf - tfb)
        b_ref = max(bf, bfb)
        wx_m3 = i3_m4 / (h * 0.5) if h > 0.0 else 0.0
        wy_m3 = i2_m4 / (b_ref * 0.5) if b_ref > 0.0 else 0.0
        aw2_m2 = h_w * tw
        aw3_m2 = bf * tf + bfb * tfb
        gamma_x = 1.05
        gamma_y = 1.20
        max_t_mm = max(tw, tf, tfb) * 1000.0
        buckling_class = "b"
    elif shape == "box":
        h = float(dims.get("h", 0.0))
        b = float(dims.get("b", 0.0))
        tf = float(dims.get("tf", 0.0))
        tw = float(dims.get("tw", tf))
        h_w = max(0.0, h - 2.0 * tf)
        b_w = max(0.0, b - 2.0 * tw)
        wx_m3 = i3_m4 / (h * 0.5) if h > 0.0 else 0.0
        wy_m3 = i2_m4 / (b * 0.5) if b > 0.0 else 0.0
        aw2_m2 = 2.0 * h_w * tw
        aw3_m2 = 2.0 * b_w * tf
        gamma_x = 1.05
        gamma_y = 1.05
        max_t_mm = max(tw, tf) * 1000.0
        buckling_class = "b"
    else:  # rect
        h = float(dims["h"] if "h" in dims else dims.get("t3", 0.0))
        b = float(dims["b"] if "b" in dims else dims.get("t2", 0.0))
        wx_m3 = i3_m4 / (h * 0.5) if h > 0.0 else 0.0
        wy_m3 = i2_m4 / (b * 0.5) if b > 0.0 else 0.0
        aw2_m2 = (2.0 / 3.0) * area_m2
        aw3_m2 = (2.0 / 3.0) * area_m2
        gamma_x = 1.20
        gamma_y = 1.20
        max_t_mm = min(h, b) * 1000.0
        buckling_class = "b"

    return {
        "A_m2": area_m2,
        "Ix_m4": i3_m4,
        "Iy_m4": i2_m4,
        "ix_m": ix_m,
        "iy_m": iy_m,
        "Wx_m3": wx_m3,
        "Wy_m3": wy_m3,
        "Aw2_m2": aw2_m2,
        "Aw3_m2": aw3_m2,
        "gamma_x": gamma_x,
        "gamma_y": gamma_y,
        "max_t_mm": max_t_mm,
        "buckling_class": buckling_class,
    }


def _compute_phi_bx(
    section: Section,
    props: dict[str, Any],
    lambda_y: float,
    fy_mpa: float,
) -> float:
    """Lateral-torsional buckling factor ``phi_bx`` per GB 50017-2017 Appendix C."""
    shape = section.shape.strip().lower()
    if shape != "i_section" or lambda_y <= 0.0:
        return 1.0

    h_m = float(section.dims.get("h", 0.0))
    tf_m = float(section.dims.get("tf", 0.0))
    a_m2 = float(props["A_m2"])
    wx_m3 = float(props["Wx_m3"])
    if h_m <= 0.0 or tf_m <= 0.0 or a_m2 <= 0.0 or wx_m3 <= 0.0:
        return 1.0

    phi_b = (
        (4320.0 / (lambda_y**2))
        * ((a_m2 * h_m) / wx_m3)
        * math.sqrt(1.0 + ((lambda_y * tf_m) / (4.4 * h_m)) ** 2)
        * (235.0 / fy_mpa)
    )
    if phi_b > 0.6:
        phi_b = 1.07 - 0.282 / phi_b
    return max(0.0, min(1.0, phi_b))


def _slenderness_limit(role: str, min_p_kn: float) -> float:
    """Allowable slenderness limit per GB 50017-2017 Table 7.4.6 & Table 7.4.7."""
    if role in ("brace", "truss"):
        return 180.0 if min_p_kn < 0.0 else 300.0
    if role in ("column", "beam") or min_p_kn < 0.0:
        return 150.0
    return 300.0


def _resolve_material_strengths(
    material: Material,
    max_t_mm: float,
) -> tuple[float, float, float]:
    """Return ``(f_design_mpa, fv_design_mpa, fy_mpa)`` from GB 50017 table or material fallback."""
    try:
        norm = _normalize_grade(material.grade)
        f_mpa, fv_mpa = gb50017_design_strength(norm, max_t_mm)
        fy_mpa = material.fy * 1e-3 if (material.fy and material.fy > 0.0) else _NOMINAL_FY_MPA[norm]
        return f_mpa, fv_mpa, fy_mpa
    except ValueError:
        if material.fy and material.fy > 0.0:
            fy_mpa = material.fy * 1e-3
            f_mpa = fy_mpa / 1.1
            fv_mpa = f_mpa / math.sqrt(3.0)
            return f_mpa, fv_mpa, fy_mpa
        raise


def check_steel_member(
    member: Member,
    i_node: Node,
    j_node: Node,
    section: Section,
    material: Material,
    forces_by_case: dict[str, MemberForceResult],
    *,
    k_eff_x: float = 1.0,
    k_eff_y: float = 1.0,
    e_mpa: float | None = None,
) -> SteelMemberCheck:
    """Evaluate strength, global stability, and slenderness per GB 50017-2017."""
    dx = j_node.xyz[0] - i_node.xyz[0]
    dy = j_node.xyz[1] - i_node.xyz[1]
    dz = j_node.xyz[2] - i_node.xyz[2]
    length_m = math.sqrt(dx * dx + dy * dy + dz * dz)
    if length_m <= 0.0:
        raise ValueError(f"Member '{member.id}' has zero length.")

    props = compute_steel_section_props(section)
    a_m2 = float(props["A_m2"])
    ix_m = float(props["ix_m"])
    iy_m = float(props["iy_m"])
    wx_m3 = float(props["Wx_m3"])
    wy_m3 = float(props["Wy_m3"])
    aw2_m2 = float(props["Aw2_m2"])
    aw3_m2 = float(props["Aw3_m2"])
    gamma_x = float(props["gamma_x"])
    gamma_y = float(props["gamma_y"])
    buckling_class: Literal["a", "b", "c", "d"] = props["buckling_class"]

    f_design_mpa, fv_design_mpa, fy_mpa = _resolve_material_strengths(
        material, float(props["max_t_mm"])
    )
    eff_e_mpa = float(e_mpa) if e_mpa is not None else (material.e * 1e-3 if material.e > 0.0 else 206000.0)

    lambda_x = k_eff_x * length_m / max(ix_m, 1e-12)
    lambda_y = k_eff_y * length_m / max(iy_m, 1e-12)
    lambda_max = max(lambda_x, lambda_y)

    phi_x = gb50017_phi(lambda_x, fy_mpa=fy_mpa, section_class=buckling_class)
    phi_y = gb50017_phi(lambda_y, fy_mpa=fy_mpa, section_class=buckling_class)
    phi_min = min(phi_x, phi_y)
    phi_bx = _compute_phi_bx(section, props, lambda_y, fy_mpa)
    phi_by = 1.0

    # Euler critical forces in kN: E_mpa * 1000 = E_kpa (kN/m^2)
    n_ex_prime_kn = (math.pi**2) * eff_e_mpa * 1000.0 * a_m2 / (1.1 * max(lambda_x, 1e-6) ** 2)
    n_ey_prime_kn = (math.pi**2) * eff_e_mpa * 1000.0 * a_m2 / (1.1 * max(lambda_y, 1e-6) ** 2)

    eta = 0.7 if section.shape.strip().lower() in ("box", "pipe") else 1.0
    beta_mx = 1.0
    beta_my = 1.0
    beta_tx = 0.85
    beta_ty = 0.85

    gov_case = "N/A"
    gov_n_kn = 0.0
    gov_v2_kn = 0.0
    gov_v3_kn = 0.0
    gov_m2_knm = 0.0
    gov_m3_knm = 0.0
    gov_strength_ratio = 0.0
    gov_stability_ratio = 0.0
    gov_stress_dc = -1.0
    min_p_kn = math.inf

    for case_name, res in forces_by_case.items():
        n_stations = min(
            len(res.p),
            len(res.v2),
            len(res.v3),
            len(res.m2),
            len(res.m3),
        )
        for idx in range(n_stations):
            n_kn = float(res.p[idx])
            v2_kn = float(res.v2[idx])
            v3_kn = float(res.v3[idx])
            m2_knm = float(res.m2[idx])
            m3_knm = float(res.m3[idx])
            min_p_kn = min(min_p_kn, n_kn)

            # 1 kN / 1 m^2 = 1 kPa = 1e-3 MPa; 1 kN*m / 1 m^3 = 1e-3 MPa
            sigma_n = abs(n_kn) * 1e-3 / max(a_m2, 1e-12)
            sigma_mx = abs(m3_knm) * 1e-3 / max(gamma_x * wx_m3, 1e-12)
            sigma_my = abs(m2_knm) * 1e-3 / max(gamma_y * wy_m3, 1e-12)
            sigma_ratio = (sigma_n + sigma_mx + sigma_my) / max(f_design_mpa, 1e-12)

            tau_2 = abs(v2_kn) * 1e-3 / max(aw2_m2, 1e-12)
            tau_3 = abs(v3_kn) * 1e-3 / max(aw3_m2, 1e-12)
            tau_ratio = max(tau_2, tau_3) / max(fv_design_mpa, 1e-12)

            st_strength = max(sigma_ratio, tau_ratio)

            if n_kn < 0.0:
                n_abs = abs(n_kn)
                m3_abs = abs(m3_knm)
                m2_abs = abs(m2_knm)

                denom_x = max(1.0 - 0.8 * n_abs / max(n_ex_prime_kn, 1e-6), 1e-6)
                denom_y = max(1.0 - 0.8 * n_abs / max(n_ey_prime_kn, 1e-6), 1e-6)

                stab_x = (
                    (n_abs * 1e-3) / max(phi_x * a_m2 * f_design_mpa, 1e-12)
                    + (beta_mx * m3_abs * 1e-3) / max(gamma_x * wx_m3 * denom_x * f_design_mpa, 1e-12)
                    + eta * (beta_ty * m2_abs * 1e-3) / max(phi_by * wy_m3 * f_design_mpa, 1e-12)
                )
                stab_y = (
                    (n_abs * 1e-3) / max(phi_y * a_m2 * f_design_mpa, 1e-12)
                    + eta * (beta_tx * m3_abs * 1e-3) / max(phi_bx * wx_m3 * f_design_mpa, 1e-12)
                    + (beta_my * m2_abs * 1e-3) / max(gamma_y * wy_m3 * denom_y * f_design_mpa, 1e-12)
                )
                st_stability = max(stab_x, stab_y)
            elif section.shape.strip().lower() == "i_section" and abs(m3_knm) > 0.0:
                st_stability = (abs(m3_knm) * 1e-3) / max(phi_bx * wx_m3 * f_design_mpa, 1e-12)
            else:
                st_stability = 0.0

            st_dc = max(st_strength, st_stability)
            if st_dc > gov_stress_dc:
                gov_stress_dc = st_dc
                gov_case = case_name
                gov_n_kn = n_kn
                gov_v2_kn = v2_kn
                gov_v3_kn = v3_kn
                gov_m2_knm = m2_knm
                gov_m3_knm = m3_knm
                gov_strength_ratio = st_strength
                gov_stability_ratio = st_stability

    if min_p_kn is math.inf:
        min_p_kn = 0.0

    lambda_limit = _slenderness_limit(member.role, min_p_kn)
    slenderness_ratio = lambda_max / lambda_limit

    max_all = max(gov_strength_ratio, gov_stability_ratio, slenderness_ratio)
    governing_ratio = max_all if slenderness_ratio > 1.0 else max(gov_strength_ratio, gov_stability_ratio)

    if max_all > 1.0:
        status = CheckStatus.FAIL
    elif max_all > 0.90:
        status = CheckStatus.WARN
    else:
        status = CheckStatus.PASS

    notes_parts: list[str] = []
    if slenderness_ratio > 1.0:
        notes_parts.append(f"Slenderness exceeded ({lambda_max:.1f} > {lambda_limit:.0f})")
    if gov_stability_ratio > gov_strength_ratio and gov_stability_ratio > 0.0:
        notes_parts.append("Stability governed")
    elif gov_strength_ratio > 0.0:
        notes_parts.append("Strength governed")

    return SteelMemberCheck(
        member_id=member.id,
        role=member.role,
        section_id=section.id,
        shape=section.shape,
        material_grade=material.grade,
        governing_case=gov_case,
        length_m=length_m,
        k_eff=max(k_eff_x, k_eff_y),
        area_cm2=a_m2 * 1e4,
        ix_cm=ix_m * 1e2,
        iy_cm=iy_m * 1e2,
        wx_cm3=wx_m3 * 1e6,
        wy_cm3=wy_m3 * 1e6,
        n_kn=gov_n_kn,
        v2_kn=gov_v2_kn,
        v3_kn=gov_v3_kn,
        m2_knm=gov_m2_knm,
        m3_knm=gov_m3_knm,
        f_design_mpa=f_design_mpa,
        fv_design_mpa=fv_design_mpa,
        buckling_class=buckling_class,
        lambda_x=lambda_x,
        lambda_y=lambda_y,
        lambda_max=lambda_max,
        lambda_limit=lambda_limit,
        slenderness_ratio=slenderness_ratio,
        phi_x=phi_x,
        phi_y=phi_y,
        phi_min=phi_min,
        strength_ratio=gov_strength_ratio,
        stability_ratio=gov_stability_ratio,
        governing_ratio=governing_ratio,
        status=status,
        notes="; ".join(notes_parts),
    )


def check_all_steel_members(
    model: UsmModel,
    cases: list[str] | None = None,
    k_eff_by_role: dict[str, float] | None = None,
) -> list[SteelMemberCheck]:
    """Run GB 50017-2017 checks on all steel members in a ``UsmModel``."""
    nodes_by_id = {n.id: n for n in model.nodes}
    sections_by_id = {s.id: s for s in model.sections}
    materials_by_id = {m.id: m for m in model.materials}

    all_member_forces = model.results.member_forces if model.results is not None else {}
    target_cases = cases if cases is not None else list(all_member_forces.keys())

    checks: list[SteelMemberCheck] = []
    for member in model.members:
        section = sections_by_id.get(member.section_id)
        if section is None:
            continue
        material = materials_by_id.get(section.material_id)
        if material is None or material.type != "steel":
            continue
        i_node = nodes_by_id.get(member.i_node)
        j_node = nodes_by_id.get(member.j_node)
        if i_node is None or j_node is None:
            continue

        forces_by_case = {
            case_name: all_member_forces[case_name][member.id]
            for case_name in target_cases
            if case_name in all_member_forces and member.id in all_member_forces[case_name]
        }
        k_eff = k_eff_by_role.get(member.role, 1.0) if k_eff_by_role else 1.0
        checks.append(
            check_steel_member(
                member,
                i_node,
                j_node,
                section,
                material,
                forces_by_case,
                k_eff_x=k_eff,
                k_eff_y=k_eff,
            )
        )
    return checks


__all__ = [
    "check_all_steel_members",
    "check_steel_member",
    "compute_steel_section_props",
    "gb50017_design_strength",
    "gb50017_phi",
]
